import logging
import mimetypes
import os
from pathlib import Path

logger = logging.getLogger(__name__)

from django.contrib.auth.models import User, Group
from django.shortcuts import get_object_or_404, redirect
from django.db import transaction
from django.db.models import Max, F, Count, Q, Sum, Subquery, OuterRef, Prefetch
from django.db.utils import OperationalError
from django.utils.crypto import constant_time_compare
from django.utils.cache import patch_vary_headers
from django.http import HttpResponse, Http404, FileResponse, HttpResponseServerError
from django.core.files.base import File
from django.core.cache import cache
from django.utils.timezone import now
from rest_framework import viewsets, views, mixins, generics, exceptions, status as drfstatus
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated, SAFE_METHODS, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from dj_rest_auth.views import PasswordChangeView, PasswordResetView, PasswordResetConfirmView, LoginView
from dj_rest_auth.registration.views import RegisterView
from oidc_provider.views import AuthorizeView
from oidc_provider.models import Client as OIDCClient
from fuzzywuzzy import fuzz, process
from collections import OrderedDict
from dateutil import relativedelta
from PIL import Image, ImageDraw, ImageFont, ImageOps, JpegImagePlugin
import icalendar
import datetime, time
import io
import csv
import xmltodict
import json
import base64
import binascii
import requests

from . import models, serializers, utils, utils_paypal, utils_stats, utils_ldap, utils_email, utils_mediawiki, utils_todo
from .throttles import (
    LoggingThrottle,
    LoginIPThrottle,
    LoginIdentifierThrottle,
    PasswordResetIPThrottle,
    PasswordResetEmailThrottle,
    PasswordResetConfirmIPThrottle,
    PasswordChangeUserThrottle,
    RegistrationIPThrottle,
)
from .permissions import (
    is_admin_director,
    AllowMetadata,
    IsObjOwnerOrAdmin,
    IsSessionInstructorOrAdmin,
    ReadOnly,
    IsAdmin,
    IsVetter,
    IsAdminOrReadOnly,
    IsInstructorOrReadOnly,
    IsSessionInstructorOrAdminOrReadOnly,
)
from .. import settings, secrets

# define some shortcuts
Base = viewsets.GenericViewSet
List = mixins.ListModelMixin
Retrieve = mixins.RetrieveModelMixin
Create = mixins.CreateModelMixin
Update = mixins.UpdateModelMixin
Destroy = mixins.DestroyModelMixin


class IsProtospaceIP(BasePermission):
    def has_permission(self, request, view):
        return utils.is_request_from_protospace(request)


NUM_RESULTS = 100


class SearchViewSet(Base, Retrieve):
    permission_classes = [AllowMetadata | IsAuthenticated]

    def get_serializer_class(self):
        if is_admin_director(self.request.user) and self.action == 'retrieve':
            return serializers.AdminSearchSerializer
        elif self.request.user.member.is_vetter and self.action == 'retrieve':
            return serializers.VetterSearchSerializer
        elif self.request.user.member.is_instructor and self.action == 'retrieve':
            return serializers.InstructorSearchSerializer
        elif self.request.user.member.vetted_date:
            return serializers.VettedSearchSerializer
        else:
            return serializers.SearchSerializer

    def get_queryset(self):
        queryset = models.Member.objects.all()
        search = self.request.data.get('q', '').lower()
        sort = self.request.data.get('sort', '').lower()

        if not cache.touch('search_strings'):
            utils.gen_search_strings() # init cache

        search_strings = cache.get('search_strings', {})

        if len(search):
            choices = search_strings.keys()

            # get exact starts with matches
            results = [x for x in choices if x.startswith(search)]
            # then get exact substring matches
            results += [x for x in choices if search in x]

            if len(results) == 0 and len(search) >= 3 and '@' not in search:
                # then get fuzzy matches, but not for emails
                fuzzy_results = process.extract(search, choices, limit=20, scorer=fuzz.token_set_ratio)
                results += [x[0] for x in fuzzy_results]

            # remove dupes, truncate list
            results = list(OrderedDict.fromkeys(results))[:20]

            result_ids = [search_strings[x] for x in results]
            try:
                result_objects = [queryset.get(id=x) for x in result_ids]
            except models.Member.DoesNotExist as e:
                raise models.Member.DoesNotExist(
                    f"{e}\n**** You may need to regenerate search strings with python manage.py run_hourly ****"
                ) from e

            queryset = result_objects
            logging.info('Search for: {}, results: {}'.format(search, len(queryset)))
        elif self.action == 'create':
            if sort == 'recently_vetted':
                queryset = queryset.filter(vetted_date__isnull=False)
                queryset = queryset.order_by('-vetted_date', '-id')
            elif sort == 'newest_active':
                queryset = queryset.filter(paused_date__isnull=True)
                queryset = queryset.order_by('-current_start_date', '-id')
            elif sort == 'newest_overall':
                queryset = queryset.order_by('-current_start_date', '-id')
            elif sort == 'oldest_active':
                queryset = queryset.filter(paused_date__isnull=True)
                queryset = queryset.order_by('application_date', 'id')
            elif sort == 'oldest_overall':
                queryset = queryset.filter(application_date__isnull=False)
                queryset = queryset.order_by('application_date', 'id')
            elif sort == 'recently_inactive':
                queryset = queryset.filter(paused_date__isnull=False)
                queryset = queryset.order_by('-paused_date')
            elif sort == 'is_director':
                queryset = queryset.filter(is_director=True)
                queryset = queryset.order_by('application_date', 'id')
            elif sort == 'is_admin':
                queryset = queryset.exclude(is_director=False, is_staff=False, user__is_staff=False)
                queryset = queryset.order_by('application_date', 'id')
            elif sort == 'is_instructor':
                queryset = queryset.filter(paused_date__isnull=True, is_instructor=True)
                queryset = queryset.order_by('application_date', 'id')
            elif sort == 'is_vetter':
                queryset = queryset.filter(paused_date__isnull=True, is_vetter=True)
                queryset = queryset.order_by('application_date', 'id')
            elif sort == 'due':
                queryset = queryset.filter(status='Due')
                queryset = queryset.order_by('expire_date', 'id')
            elif sort == 'overdue':
                queryset = queryset.filter(status='Overdue')
                queryset = queryset.order_by('expire_date', 'id')
            elif sort == 'last_scanned':
                if self.request.user.member.allow_last_scanned:
                    queryset = queryset.filter(allow_last_scanned=True)
                    queryset = queryset.annotate(
                        last_scanned=Max('user__cards__last_seen'),
                    ).exclude(last_scanned__isnull=True).order_by('-last_scanned')
                else:
                    queryset = []
            elif sort == 'pinball_score':
                queryset = queryset.annotate(
                    pinball_score=Max('user__scores__score', filter=Q(user__scores__id__gte=6720)),
                ).exclude(pinball_score__isnull=True).order_by('-pinball_score')
            elif sort == 'storage':
                queryset = queryset.annotate(
                    storage_count=Count('user__storage'),
                ).exclude(storage_count=0).order_by('-storage_count', 'id')
            elif sort == 'everyone':
                queryset = queryset.annotate(
                    protocoin_sum=Sum('user__transactions__protocoin'),
                    tx_sum=Sum('user__transactions__amount'),
                ).order_by('-protocoin_sum', '-tx_sum', 'id')
            elif sort == 'best_looking':
                queryset = []

        return queryset

    # must POST so query string doesn't change so preflight request is cached
    # to save an OPTIONS request so search is fast
    def create(self, request):
        try:
            seq = int(request.data.get('seq', 0))
        except ValueError:
            seq = 0

        search = self.request.data.get('q', '').lower()
        page = self.request.data.get('page', 0)
        queryset = self.get_queryset()
        total = len(queryset)

        start = int(page) * NUM_RESULTS - 80
        queryset = queryset[max(start,0):start+NUM_RESULTS]

        if self.request.user.member.vetted_date:
            serializer = serializers.VettedSearchSerializer(queryset, many=True)
        else:
            serializer = serializers.SearchSerializer(queryset, many=True)

        return Response({'seq': seq, 'results': serializer.data, 'total': total})


class MemberViewSet(Base, Retrieve, Update):
    permission_classes = [AllowMetadata | IsAuthenticated, IsObjOwnerOrAdmin]
    queryset = models.Member.objects.all()

    def get_serializer_class(self):
        if is_admin_director(self.request.user):
            return serializers.AdminMemberSerializer
        else:
            return serializers.MemberSerializer

    def perform_update(self, serializer):
        member = serializer.save()
        utils.tally_membership_months(member)

    @action(detail=True, methods=['post'])
    def pause(self, request, pk=None):
        if not is_admin_director(self.request.user):
            raise exceptions.PermissionDenied()
        member = self.get_object()
        member.status = 'Paused Member'
        member.paused_date = utils.today_local_tz()
        member.save()

        msg = 'Member has been paused: {} {}'.format(member.preferred_name, member.last_name)
        utils.alert_tanner(msg)
        logger.info(msg)
        return Response(200)

    @action(detail=True, methods=['post'])
    def unpause(self, request, pk=None):
        if not is_admin_director(self.request.user):
            raise exceptions.PermissionDenied()

        today = utils.today_local_tz()
        member = self.get_object()

        difference = utils.today_local_tz() - member.paused_date
        if difference.days > 370:  # give some leeway
            logging.info('Member has been away for %s days (since %s), unvetting...', difference.days, member.paused_date)
            member.vetted_date = None
            member.orientation_date = None
            member.lathe_cert_date = None
            member.mill_cert_date = None
            member.wood_cert_date = None
            member.wood2_cert_date = None
            member.tormach_cnc_cert_date = None
            member.precix_cnc_cert_date = None
            member.embroidery_cert_date = None
            member.rabbit_cert_date = None
            member.trotec_cert_date = None
            member.mopa_cert_date = None
            member.eufymakeuv_cert_date = None
            member.scanner_cert_date = None

        member.current_start_date = today
        member.paused_date = None
        if not member.monthly_fees:
            member.monthly_fees = 55

        member.save()
        utils.tally_membership_months(member)
        utils_stats.changed_card()
        return Response(200)

    @action(detail=True, methods=['post'], permission_classes=[AllowMetadata | IsAdmin | IsVetter])
    def vet(self, request, pk=None):
        member = self.get_object()

        PRECIX_COURSE = 428
        attended_precix = models.Training.objects.filter(
            user=member.user,
            session__course__id=PRECIX_COURSE,
            session__datetime__gte=member.current_start_date,
            attendance_status='Attended',
        ).exists()

        if attended_precix:
            logging.info('Auto-certifying precix...')
            if utils_ldap.is_configured():
                utils_ldap.add_to_group(member, 'CNC-Precix-Users')
            member.precix_cnc_cert_date = utils.today_local_tz()

        RABBIT_COURSE = 247
        attended_rabbit = models.Training.objects.filter(
            user=member.user,
            session__course__id=RABBIT_COURSE,
            session__datetime__gte=member.current_start_date,
            attendance_status='Attended',
        ).exists()

        if attended_rabbit:
            logging.info('Auto-certifying rabbit...')
            if utils_ldap.is_configured():
                utils_ldap.add_to_group(member, 'Laser Users')
            member.rabbit_cert_date = utils.today_local_tz()

        TROTEC_COURSE = 321
        attended_trotec = models.Training.objects.filter(
            user=member.user,
            session__course__id=TROTEC_COURSE,
            session__datetime__gte=member.current_start_date,
            attendance_status='Attended',
        ).exists()

        if attended_trotec:
            logging.info('Auto-certifying trotec...')
            if utils_ldap.is_configured():
                utils_ldap.add_to_group(member, 'Trotec Users')
            member.trotec_cert_date = utils.today_local_tz()

        MOPA_COURSE = 519
        attended_mopa = models.Training.objects.filter(
            user=member.user,
            session__course__id=MOPA_COURSE,
            session__datetime__gte=member.current_start_date,
            attendance_status='Attended',
        ).exists()

        if attended_mopa:
            logging.info('Auto-certifying MOPA...')
            if utils_ldap.is_configured():
                utils_ldap.add_to_group(member, 'MOPA Users')
            member.mopa_cert_date = utils.today_local_tz()

        EUFYMAKEUV_COURSE = 520
        attended_eufymakeuv = models.Training.objects.filter(
            user=member.user,
            session__course__id=EUFYMAKEUV_COURSE,
            session__datetime__gte=member.current_start_date,
            attendance_status='Attended',
        ).exists()
            
        if attended_eufymakeuv:
            logging.info('Auto-certifying EUFYMAKEUV...')
            if utils_ldap.is_configured():   
                utils_ldap.add_to_group(member, 'Eufymake Users')
            member.eufymakeuv_cert_date = utils.today_local_tz()

        member.vetted_date = utils.today_local_tz()
        member.save()
        return Response(200)

    @action(detail=True, methods=['get'], permission_classes=[AllowMetadata | IsAdmin | IsVetter])
    def card_photo(self, request, pk=None):
        member = self.get_object()
        if not member.photo_large:
            raise Http404
        card_photo = utils.gen_card_photo(member)
        return FileResponse(card_photo, filename='card.jpg')

    @action(detail=True, methods=['get'], permission_classes=[AllowMetadata | IsAuthenticated])
    def photo(self, request, pk=None):
        size = request.query_params.get('size', '')
        if size not in ('small', 'medium', 'large'):
            raise exceptions.ValidationError(dict(size='Choose small, medium, or large.'))

        member = self.get_object()
        is_owner = member.user_id == request.user.id
        is_admin = is_admin_director(request.user)

        try:
            viewer_member = request.user.member
        except models.Member.DoesNotExist:
            viewer_member = None

        if size == 'medium' and not (is_owner or is_admin):
            raise exceptions.PermissionDenied()

        if size == 'large' and not (
            is_owner
            or is_admin
            or viewer_member and (
                viewer_member.vetted_date
                or viewer_member.is_instructor
                or viewer_member.is_vetter
            )
        ):
            raise exceptions.PermissionDenied()

        filename = getattr(member, 'photo_' + size)
        if not filename:
            raise Http404

        photo_path = utils.MEMBER_PHOTOS_FOLDER + filename
        if not os.path.isfile(photo_path):
            raise Http404

        try:
            photo_stream = open(photo_path, 'rb')
        except OSError:
            logger.exception('Unable to open member photo: %s', photo_path)
            raise Http404

        response = FileResponse(
            photo_stream,
            filename=os.path.basename(photo_path),
            content_type=mimetypes.guess_type(photo_path)[0] or 'application/octet-stream',
        )
        response['Cache-Control'] = 'private, max-age=300'
        patch_vary_headers(response, ('Authorization',))
        return response

    @action(detail=True, methods=['get'])
    def member_forms(self, request, pk=None):
        member = self.get_object()
        response = FileResponse(
            utils.gen_member_forms(member),
            filename='member_form.pdf',
            content_type='application/pdf',
        )
        response['Cache-Control'] = 'private, no-store'
        return response


class CardViewSet(Base, Create, Retrieve, Update):
    permission_classes = [AllowMetadata | IsAdmin | IsVetter]
    queryset = models.Card.objects.all()
    serializer_class = serializers.CardSerializer

    def perform_create(self, serializer):
        serializer.save()
        utils_stats.changed_card()

    def perform_update(self, serializer):
        serializer.save()
        utils_stats.changed_card()


# TODO: return nested list of sessions, limited with Prefetch:
#       https://stackoverflow.com/a/58689019
class CourseViewSet(Base, List, Retrieve, Create, Update):
    permission_classes = [AllowMetadata | IsAuthenticatedOrReadOnly, IsAdminOrReadOnly | IsInstructorOrReadOnly]
    queryset = models.Course.objects.annotate(
        recent_date=Max('sessions__datetime'),
    ).order_by(
        '-num_interested',
        '-recent_date',
    )

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == 'retrieve':
            sessions = models.Session.objects.select_related(
                'course', 'instructor__member',
            ).annotate(
                student_count=Count(
                    'students',
                    filter=~Q(students__attendance_status='Withdrawn')
                    | Q(students__attendance_status__isnull=True),
                ),
            )
            queryset = queryset.prefetch_related(Prefetch('sessions', queryset=sessions))
        return queryset

    def get_serializer_class(self):
        if self.action == 'list':
            return serializers.CourseListSerializer
        else:
            return serializers.CourseDetailSerializer


class SessionViewSet(Base, List, Retrieve, Create, Update):
    permission_classes = [AllowMetadata | IsAuthenticatedOrReadOnly, IsSessionInstructorOrAdminOrReadOnly]

    def get_queryset(self):
        if self.action == 'list':
            week_ago = now() - datetime.timedelta(days=7)
            year_ago = now() - datetime.timedelta(days=365)

            return models.Session.objects.annotate(
                course_count=Count(
                    'course__sessions',
                    filter=Q(
                        course__sessions__datetime__gte=year_ago,
                    ),
                ),
            ).filter(
                datetime__gte=week_ago,
            ).order_by(
                '-course_count',
                '-course_id',
                'datetime',
            )
        else:
            return models.Session.objects.all()

    def get_serializer_class(self):
        if self.action == 'list':
            return serializers.SessionListSerializer

        if self.action == 'create':
            return serializers.SessionSerializer

        if self.detail: # True for retrieve, update, etc.
            session = self.get_object()
            if is_admin_director(self.request.user) or session.instructor == self.request.user:
                return serializers.SessionSerializer

        return serializers.SessionStudentSerializer

    def perform_update(self, serializer):
        old_instructor_id = serializer.instance.instructor_id
        session = serializer.save()

        if session.instructor_id != old_instructor_id:
            try:
                utils_email.send_session_instructor_changed_email(session)
            except Exception as e:
                msg = 'Problem sending instructor assignment email: ' + str(e)
                logger.exception(msg)
                utils.alert_tanner(msg)

    def perform_create(self, serializer):
        data = self.request.data
        session = serializer.save(instructor=self.request.user)

        # update next class and upcoming count
        utils_stats.calc_next_events()

        # ensure session datetime is at least 1 day in the future
        # before sending interest emails
        if session.datetime < now() + datetime.timedelta(days=1):
            logging.info('Session is in the past or too soon, not sending interest emails.')
            return

        max_students = session.max_students or 0
        unlimited_students = max_students == 0

        # ensure session has enough slots available before sending emails
        # except for the 3D printing course which often has two
        if not unlimited_students and session.course.id != 471 and max_students <= 2:
            logging.info('Session doesn\'t have enough slots, not sending interest emails.')
            return

        num_emails_to_send = max_students * 3

        if num_emails_to_send > 20:
            num_emails_to_send = 20

        if unlimited_students:
            num_emails_to_send = 20

        recent_attendance = models.Training.objects.filter(
            user=OuterRef('user'),
            attendance_status='Attended'
        ).order_by('-session__datetime').values('session__datetime')[:1]

        interests = models.Interest.objects.filter(
            course=session.course,
            satisfied_by__isnull=True,
            user__member__paused_date__isnull=True
        ).annotate(
            last_attended=Subquery(recent_attendance)
        ).order_by(F('last_attended').desc(nulls_last=True))[:num_emails_to_send]

        for num, interest in enumerate(interests):
            msg = 'Sending email {} / {}...'.format(num+1, len(interests))
            if data.get('request_id'): utils_stats.set_progress(data['request_id'], msg, replace=True)

            try:
                utils_email.send_interest_email(interest)
            except BaseException as e:
                msg = 'Problem sending interest email: ' + str(e)
                logger.exception(msg)
                utils.alert_tanner(msg)

        interest_ids = interests.values('id')
        num_satisfied = models.Interest.objects.filter(id__in=interest_ids).update(satisfied_by=session)

        msg = 'Recounting interests...'
        if data.get('request_id'): utils_stats.set_progress(data['request_id'], msg)
        utils_stats.calc_num_interested()

        logging.info('Satisfied %s interests.', num_satisfied)

    def generate_ical(self, session):
        cal = icalendar.Calendar()
        cal.add('prodid', '-//Protospace//Spaceport//')
        cal.add('version', '2.0')

        event = icalendar.Event()
        event.add('summary', session.course.name)
        event.add('dtstart', session.datetime)
        event.add('dtend', session.datetime + datetime.timedelta(hours=1))
        event.add('dtstamp', now())

        cal.add_component(event)

        return cal.to_ical()

    @action(detail=True, methods=['get'])
    def download_ical(self, request, pk=None):
        session = get_object_or_404(models.Session, id=pk)
        user = self.request.user

        ical_file = self.generate_ical(session).decode()

        response = FileResponse(ical_file, filename='event.ics')
        response['Content-Type'] = 'text/calendar'
        response['Content-Disposition'] = 'attachment; filename="event.ics"'

        return response

    @action(detail=True, methods=['post'], permission_classes=[AllowMetadata | IsAuthenticated])
    def email_ical(self, request, pk=None):
        session = get_object_or_404(models.Session, id=pk)
        user = self.request.user

        ical_file = self.generate_ical(session).decode()

        utils_email.send_ical_email(user.member, session, ical_file)

        return Response(200)

    @action(detail=False, methods=['get'])
    def all(self, request):
        sessions = models.Session.objects.order_by('datetime')
        serializer = serializers.SessionListSerializer(sessions, many=True)

        result = {
            "count": sessions.count(),
            "next": None,
            "previous": None,
            "results": serializer.data,
        }
        return Response(result)


class TrainingViewSet(Base, Retrieve, Create, Update):
    permission_classes = [AllowMetadata | IsAuthenticated, IsObjOwnerOrAdmin | IsSessionInstructorOrAdmin]
    serializer_class = serializers.TrainingSerializer
    queryset = models.Training.objects.all()

    def get_serializer_class(self):
        user = self.request.user
        if is_admin_director(user) or user.member.is_instructor:
            return serializers.TrainingSerializer
        else:
            return serializers.StudentTrainingSerializer

    def update_cert(self, session, member, status):
        def check_attendance(requires_vetted=False):
            if requires_vetted:
                if status == 'Attended' and member.vetted_date:
                    logging.info('Granting certification: %s', session.course.name)
                    return utils.today_local_tz()
            else:
                if status == 'Attended':
                    logging.info('Granting certification: %s', session.course.name)
                    return utils.today_local_tz()

            logging.info('Not granting certification: %s', session.course.name)
            return None

        # always update cert date incase member is returning and gets recertified
        if session.course.id == 249:
            member.orientation_date = check_attendance()
        elif session.course.id in [463, 261]:
            member.wood_cert_date = check_attendance()
        elif session.course.id == 401:
            member.wood2_cert_date = check_attendance()
        elif session.course.id == 281:
            member.lathe_cert_date = check_attendance()
        elif session.course.id == 283:
            member.mill_cert_date = check_attendance()
        elif session.course.id == 259:
            member.tormach_cnc_cert_date = check_attendance()
        elif session.course.id == 428:
            member.precix_cnc_cert_date = check_attendance(requires_vetted=True)

            if utils_ldap.is_configured():
                if member.precix_cnc_cert_date:
                    utils_ldap.add_to_group(member, 'CNC-Precix-Users')
                else:
                    utils_ldap.remove_from_group(member, 'CNC-Precix-Users')
        elif session.course.id == 247:
            member.rabbit_cert_date = check_attendance(requires_vetted=True)

            if utils_ldap.is_configured():
                if member.rabbit_cert_date:
                    utils_ldap.add_to_group(member, 'Laser Users')
                else:
                    utils_ldap.remove_from_group(member, 'Laser Users')
        elif session.course.id == 321:
            member.trotec_cert_date = check_attendance(requires_vetted=True)

            if utils_ldap.is_configured():
                if member.trotec_cert_date:
                    utils_ldap.add_to_group(member, 'Trotec Users')
                else:
                    utils_ldap.remove_from_group(member, 'Trotec Users')
        elif session.course.id == 519:
            member.mopa_cert_date = check_attendance(requires_vetted=True)

            if utils_ldap.is_configured():
                if member.mopa_cert_date:
                    utils_ldap.add_to_group(member, 'MOPA Users')
                else:
                    utils_ldap.remove_from_group(member, 'MOPA Users')
        elif session.course.id == 520:
            member.eufymakeuv_cert_date = check_attendance(requires_vetted=False)
            
            if utils_ldap.is_configured():  
                if member.eufymakeuv_cert_date:
                    utils_ldap.add_to_group(member, 'Eufymake Users')
                else:
                    utils_ldap.remove_from_group(member, 'Eufymake Users')
        elif session.course.id == 447:
            member.embroidery_cert_date = check_attendance()

        member.save()

    def perform_create(self, serializer):
        user = self.request.user
        data = self.request.data
        session_id = data['session']
        status = data['attendance_status']
        session = get_object_or_404(models.Session, id=session_id)

        if (
            not data.get('member_id')
            and not is_admin_director(user)
            and session.instructor != user
            and status not in ['Waiting for payment', 'Withdrawn']
        ):
            raise exceptions.PermissionDenied('Only the session instructor can update attendance.')

        if data.get('member_id', None):
            if not (is_admin_director(user) or session.instructor == user):
                raise exceptions.ValidationError(dict(non_field_errors='Not allowed to register others'))

            member = get_object_or_404(models.Member, id=data['member_id'])
            user = member.user
            course_id = session.course.id
            tags = session.course.tags

            if 'Protospace' not in tags and 'Event' not in tags and 'Outing' not in tags and user == session.instructor:
                info = 'User: {}, Course: {}, date: {}, tags: {}'.format(user.username, session.course.name, session.datetime, tags)
                msg = 'Self-register trickery detected:\n' + info + '\n' + str(data)
                utils.alert_tanner(msg)
                raise exceptions.ValidationError(dict(non_field_errors='Can\'t register the instructor.'))

            training1 = models.Training.objects.filter(user=user, session=session)
            if training1.exists():
                raise exceptions.ValidationError(dict(non_field_errors='Already registered, refresh the page'))

            self.update_cert(session, member, status)

            serializer.save(user=user, attendance_status=status)
        else:
            training = models.Training.objects.filter(user=user, session=session)

            if training.exists():
                raise exceptions.ValidationError(dict(non_field_errors='Already registered, refresh the page'))
            if user == session.instructor:
                raise exceptions.ValidationError(dict(non_field_errors='You are teaching this session'))

            if session.max_students and session.students.exclude(attendance_status='Withdrawn').count() >= session.max_students:
                raise exceptions.ValidationError(dict(non_field_errors='Class is full.'))

            if status == 'Waiting for payment' and session.cost == 0:
                status = 'Confirmed'

            serializer.save(user=user, attendance_status=status)

    def perform_update(self, serializer):
        user = self.request.user
        data = self.request.data
        session_id = data['session']
        status = data['attendance_status']
        requested_status = status
        session = get_object_or_404(models.Session, id=session_id)

        if status == 'Waiting for payment' and session.cost == 0:
            status = 'Confirmed'

        training = serializer.instance
        if (
            not is_admin_director(user)
            and training.session.instructor != user
            and requested_status not in ['Waiting for payment', 'Withdrawn']
        ):
            raise exceptions.PermissionDenied('Only the session instructor can update attendance.')

        if (
            status == 'Withdrawn'
            and 'Protospace' not in session.course.tags
            and 'Event' not in session.course.tags
            and 'Outing' not in session.course.tags
            and now() + datetime.timedelta(days=1) > session.datetime
            and not ((is_admin_director(user) or session.instructor == user) and 'student_id' in data)
        ):
            raise exceptions.ValidationError(dict(non_field_errors='Can\'t withdraw 24h before class or after. Contact instructor.'))

        if (
            status == 'Waiting for payment'
            and session.max_students
            and session.students.exclude(attendance_status='Withdrawn').count() >= session.max_students
            and not ((is_admin_director(user) or session.instructor == user) and 'student_id' in data)
        ):
            raise exceptions.ValidationError(dict(non_field_errors='Class is full.'))

        training = serializer.save(attendance_status=status)
        member = training.user.member

        if (is_admin_director(user) or session.instructor == user) and 'student_id' in data:
            logging.info('Updating cert...')
            self.update_cert(session, member, status)

    @action(detail=True, methods=['post'], permission_classes=[AllowMetadata | IsAuthenticated, IsSessionInstructorOrAdmin])
    def refund(self, request, pk=None):
        training = self.get_object()

        if training.paid_date is None:
            raise exceptions.ValidationError(dict(non_field_errors='This training has not been paid for yet, so it cannot be refunded.'))

        training.attendance_status = 'Withdrawn'
        training.paid_date = None
        training.save()

        cost = training.session.cost
        if cost > 0:
            memo = 'Protocoin - Refund ₱ {} for {}, session: {}, training: {}'.format(
                cost,
                training.session.course.name,
                str(training.session.id),
                str(training.id),
            )
            tx = models.Transaction.objects.create(
                user=training.user,
                protocoin=cost,
                amount=0,
                number_of_membership_months=0,
                account_type='Protocoin',
                category='OnAcct',
                info_source='System',
                memo=memo,
                recorder=request.user,
            )
            utils.log_transaction(tx)

        # TODO: should we also revoke certs here if applicable? For now, following request scope.
        return Response(200)


class QuizViewSet(Base):
    permission_classes = [AllowMetadata | IsAuthenticated]

    @action(detail=True, methods=['post'])
    def submit(self, request, pk):
        quiz = pk
        data = request.data
        user = request.user
        member = user.member

        if quiz == 'sawstop':
            if member.wood_cert_date:
                raise exceptions.ValidationError(dict(non_field_errors='Already certified.'))

            # TODO: check if cert requires vetting?

            WOOD1_COURSE = 261
            attended_wood1 = models.Training.objects.filter(user=user, session__course__id=WOOD1_COURSE, attendance_status='Attended').exists()

            NMO_COURSE = 249
            attended_nmo = models.Training.objects.filter(user=user, session__course__id=NMO_COURSE, attendance_status='Attended').exists() or member.orientation_date

            if not attended_nmo:
                raise exceptions.ValidationError(dict(non_field_errors='You haven\'t attended a New Member Orientation yet.'))

            if not attended_wood1:
                raise exceptions.ValidationError(dict(non_field_errors='You haven\'t attended a Wood I class yet.'))

            if not secrets.SAWSTOP_QUIZ_ANSWERS:
                raise exceptions.ValidationError(dict(non_field_errors='This quiz is misconfigured.'))

            if data.dict() != secrets.SAWSTOP_QUIZ_ANSWERS:
                raise exceptions.ValidationError(dict(non_field_errors='At least one answer is incorrect.'))

            logging.info('Granting quiz certification: %s', quiz)

            member.wood_cert_date = utils.today_local_tz()
            member.save()

        elif quiz == 'scanner':
            if member.scanner_cert_date:
                raise exceptions.ValidationError(dict(non_field_errors='Already certified.'))

            NMO_COURSE = 249
            attended_nmo = models.Training.objects.filter(user=user, session__course__id=NMO_COURSE, attendance_status='Attended').exists() or member.orientation_date

            if not attended_nmo:
                raise exceptions.ValidationError(dict(non_field_errors='You haven\'t attended a New Member Orientation yet.'))

            if not secrets.SCANNER_QUIZ_ANSWERS:
                raise exceptions.ValidationError(dict(non_field_errors='This quiz is misconfigured.'))

            if data.dict() != secrets.SCANNER_QUIZ_ANSWERS:
                raise exceptions.ValidationError(dict(non_field_errors='At least one answer is incorrect.'))

            logging.info('Granting quiz certification: %s', quiz)

            member.scanner_cert_date = utils.today_local_tz()
            member.save()

        else:
            raise exceptions.ValidationError(dict(non_field_errors='Unknown quiz.'))


        return Response(200)


class TransactionViewSet(Base, List, Create, Retrieve, Update):
    permission_classes = [AllowMetadata | IsAuthenticated, IsObjOwnerOrAdmin]
    serializer_class = serializers.TransactionSerializer

    def get_permissions(self):
        if self.action == 'destroy':
            raise exceptions.PermissionDenied()
        if self.action in ['create', 'update', 'partial_update']:
            return [IsAuthenticated(), IsAdmin()]
        return super().get_permissions()

    def get_queryset(self):
        queryset = models.Transaction.objects
        month = self.request.query_params.get('month', '')
        date = self.request.query_params.get('date', '')
        member_id = self.request.query_params.get('member_id', '')
        exclude_paypal = self.request.query_params.get('exclude_paypal', '') == 'true'
        exclude_snacks = self.request.query_params.get('exclude_snacks', '') == 'true'
        exclude_dues = self.request.query_params.get('exclude_dues', '') == 'true'
        only_consumables = self.request.query_params.get('only_consumables', '') == 'true'

        if self.action == 'list':
            if month:
                try:
                    dt = datetime.datetime.strptime(month, '%Y-%m')
                except ValueError:
                    raise exceptions.ValidationError(dict(month='Should be YYYY-MM.'))
                queryset = queryset.filter(date__year=dt.year)
                queryset = queryset.filter(date__month=dt.month)
                queryset = queryset.exclude(category='Memberships:Fake Months')
            elif date:
                try:
                    dt = datetime.datetime.strptime(date, '%Y-%m-%d')
                except ValueError:
                    raise exceptions.ValidationError(dict(date='Should be YYYY-MM-DD.'))
                queryset = queryset.filter(date__year=dt.year)
                queryset = queryset.filter(date__month=dt.month)
                queryset = queryset.filter(date__day=dt.day)
                queryset = queryset.exclude(category='Memberships:Fake Months')
            else:
                queryset = queryset.exclude(report_type__isnull=True)
                queryset = queryset.exclude(report_type='')

            if member_id:
                queryset = queryset.filter(user__member__id=member_id)

            if exclude_paypal:
                queryset = queryset.exclude(account_type='PayPal')

            if exclude_snacks:
                queryset = queryset.exclude(category='Snacks')

            if exclude_dues:
                queryset = queryset.exclude(category='Membership')

            if only_consumables:
                queryset = queryset.filter(category='Consumables')
            return queryset.order_by('-date', '-id')
        else:
            return queryset.all()

    def train_paypal_hint(self, tx):
        if tx.paypal_subscr_id:
            models.PayPalHint.objects.update_or_create(
                account=tx.paypal_subscr_id,
                defaults=dict(user=tx.user),
            )

        if tx.paypal_payer_id:
            models.PayPalHint.objects.update_or_create(
                account=tx.paypal_payer_id,
                defaults=dict(user=tx.user),
            )

    def perform_create(self, serializer):
        tx = serializer.save(recorder=self.request.user)
        utils.log_transaction(tx)

        member_id = self.request.data['member_id']
        member = get_object_or_404(models.Member, id=member_id)
        utils.tally_membership_months(member)

    def perform_update(self, serializer):
        old_member = None
        if serializer.instance and serializer.instance.user:
            old_member = getattr(serializer.instance.user, 'member', None)

        tx = serializer.save()
        utils.log_transaction(tx)

        member_id = self.request.data['member_id']
        member = get_object_or_404(models.Member, id=member_id)
        utils.tally_membership_months(member)

        if old_member and old_member.id != member.id:
            utils.tally_membership_months(old_member)

        self.train_paypal_hint(tx)

    def list(self, request):
        if not is_admin_director(self.request.user):
            raise exceptions.PermissionDenied()
        return super().list(request)

    @action(detail=False, methods=['get'])
    def summary(self, request):
        txs = models.Transaction.objects
        month = self.request.query_params.get('month', '')

        try:
            dt = datetime.datetime.strptime(month, '%Y-%m')
        except ValueError:
            raise exceptions.ValidationError(dict(month='Should be YYYY-MM.'))

        txs = txs.filter(date__year=dt.year)
        txs = txs.filter(date__month=dt.month)
        txs = txs.exclude(category='Memberships:Fake Months')

        result = []

        for category in ['Membership', 'Snacks', 'OnAcct', 'Donation', 'Consumables', 'Purchases', 'Reimburse']:
            result.append(dict(
                category = category,
                dollar = txs.filter(category=category).aggregate(Sum('amount'))['amount__sum'] or 0,
                protocoin = -1 * (txs.filter(category=category).aggregate(Sum('protocoin'))['protocoin__sum'] or 0),
            ))

        return Response(result)


class UserView(views.APIView):
    permission_classes = [AllowMetadata | IsAuthenticated]

    def get(self, request):
        serializer = serializers.UserSerializer(request.user)
        return Response(serializer.data)


class PingView(views.APIView):
    permission_classes = [AllowMetadata | IsAuthenticated]

    def post(self, request):
        return Response(dict(app_version=settings.APP_VERSION))


class DoorViewSet(viewsets.ViewSet, List):
    permission_classes = [AllowAny]

    def list(self, request):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.DOOR_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.DOOR_API_TOKEN):
            raise exceptions.PermissionDenied()

        cards = models.Card.objects.filter(active_status='card_active').select_related('user__member')
        active_member_cards = {}

        for card in cards:
            member = card.user.member
            if member.paused_date: continue
            if not member.vetted_date: continue
            if not member.is_allowed_entry: continue

            active_member_cards[card.card_number] = '{} ({})'.format(
                member.preferred_name + ' ' + member.last_name[0],
                member.id,
            )

        return Response(active_member_cards)

    @action(detail=True, methods=['post'])
    def seen(self, request, pk=None):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.DOOR_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.DOOR_API_TOKEN):
            raise exceptions.PermissionDenied()

        card = get_object_or_404(models.Card, card_number=pk)
        card.last_seen = now()
        card.save()

        member = card.user.member
        t = utils.now_local_tz().strftime('%Y-%m-%d %H:%M:%S, %a %I:%M %p')
        logger.info('Scan - Time: {} | Name: {} {} ({})'.format(t, member.preferred_name, member.last_name, member.id))

        last_scan = dict(
            time=time.time(),
            member_id=member.id,
            first_name=member.preferred_name,
        )
        cache.set('last_scan', last_scan)

        utils_stats.calc_card_scans()

        utils.mqtt_publish('spaceport/door/scan', json.dumps(last_scan))

        return Response(200)


class LockoutViewSet(viewsets.ViewSet, List):
    permission_classes = [AllowAny]

    def list(self, request):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.DOOR_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.DOOR_API_TOKEN):
            raise exceptions.PermissionDenied()

        cards = models.Card.objects.filter(active_status='card_active')
        active_member_cards = {}

        for card in cards:
            member = card.user.member
            if member.paused_date: continue
            if not member.is_allowed_entry: continue

            authorization = {}
            authorization['id'] = member.id
            authorization['name'] = member.preferred_name + ' ' + member.last_name
            authorization['common'] = bool(member.orientation_date or member.vetted_date)
            authorization['lathe'] = bool(member.lathe_cert_date) and authorization['common']
            authorization['mill'] = bool(member.mill_cert_date) and authorization['common']
            authorization['wood'] = bool(member.wood_cert_date) and authorization['common']
            authorization['wood2'] = bool(member.wood2_cert_date) and authorization['common']
            authorization['cnc'] = bool(member.tormach_cnc_cert_date) and authorization['common']
            authorization['tormach_cnc'] = bool(member.tormach_cnc_cert_date) and authorization['common']
            authorization['precix_cnc'] = bool(member.precix_cnc_cert_date) and authorization['common']
            authorization['embroidery'] = bool(member.embroidery_cert_date) and authorization['common']
            authorization['scanner'] = bool(member.scanner_cert_date) and authorization['common']

            active_member_cards[card.card_number] = authorization

        return Response(active_member_cards)


class IpnView(views.APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        try:
            utils_paypal.process_paypal_ipn(request.data)
        except BaseException as e:
            logger.exception('IPN route - {} - {}'.format(e.__class__.__name__, str(e)))
            return HttpResponseServerError()

        return Response(200)


class StatsViewSet(viewsets.ViewSet, List):
    permission_classes = [AllowAny]

    def list(self, request):
        stats_keys = utils_stats.DEFAULTS.keys()
        cached_stats = cache.get_many(stats_keys)
        stats = utils_stats.DEFAULTS.copy()
        stats.update(cached_stats)

        user = self.request.user
        if not user.is_authenticated:
            stats.pop('alarm', None)
            stats.pop('autoscan', None)
        elif not is_admin_director(user):
            stats.pop('autoscan', None)

        stats['at_protospace'] = utils.is_request_from_protospace(request)

        return Response(stats)

    @action(detail=False, methods=['get'])
    def extras(self, request):
        extras_keys = utils_stats.EXTRAS.keys()
        cached_stats = cache.get_many(extras_keys)
        extras = utils_stats.EXTRAS.copy()
        extras.update(cached_stats)
        return Response(extras)

    @action(detail=False, methods=['get'])
    def progress(self, request):
        try:
            request_id = request.query_params['request_id']
            return Response(utils_stats.get_progress(request_id))
        except KeyError:
            raise exceptions.ValidationError(dict(request_id='This field is required.'))

    @action(detail=False, methods=['post'])
    def sign(self, request):
        try:
            sign = request.data['sign'][:500]

            sign = sign.replace('‘', '\'').replace('’', '\'')
            sign = sign.replace('“', '"').replace('”', '"')
            sign = sign.replace('…', '...')

            if sign.startswith('https://') or sign.startswith('http://'):
                cache.set('link', sign)
            else:
                cache.set('sign', sign)
                cache.set('vestaboard', sign)

            return Response(200)
        except KeyError:
            raise exceptions.ValidationError(dict(sign='This field is required.'))

    @action(detail=False, methods=['post'])
    def vestaboard(self, request):
        try:
            data = request.data['vestaboard'][:500]

            data = data.replace('‘', '\'').replace('’', '\'')
            data = data.replace('“', '"').replace('”', '"')
            data = data.replace('…', '...')

            cache.set('vestaboard', data)

            return Response(200)
        except KeyError:
            raise exceptions.ValidationError(dict(vestaboard='This field is required.'))


    @action(detail=False, methods=['post'])
    def alarm(self, request):
        # Sample messages:
        # {'data': 'Connected'}
        # {'data': 'Trouble status on'}
        # {'data': 'Exit delay in progress: Partition 1'}
        # {'data': 'Disarmed: Partition 1'}
        # {'data': 'Armed away: Partition 1'}
        # {'data': 'Alarm: Partition 1'}
        # {'data': 'Alarm: Partition 2'}
        # {'data': 'Zone alarm restored: 1'}
        # {'data': 'Zone alarm restored: 3'}
        # {'data': 'Disarmed: Partition 1'}
        # {'data': 'Disarmed: Partition 2'}

        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.ALARM_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.ALARM_API_TOKEN):
            raise exceptions.PermissionDenied()

        try:
            data = str(request.data['data'])
        except KeyError:
            raise exceptions.ValidationError(dict(data='This field is required.'))

        logging.info('Alarm data: %s', data)

        if 'Partition 2' in data:
            logging.info('Ignoring Partition 2')
            return Response(200)

        state = None
        if data.startswith('Armed'):
            state = 'Armed'
        elif data.startswith('Disarmed'):
            state = 'Disarmed'
        elif data.startswith('Exit delay in progress'):
            state = 'Exit delay'
        elif data.startswith('Alarm'):
            state = 'TRIGGERED!'

        if state:
            logging.info('Setting alarm status to: %s', state)
            alarm = dict(time=time.time(), data=state)
            cache.set('alarm', alarm)

        return Response(200)

    @action(detail=False, methods=['post'])
    def track(self, request):
        if 'name' not in request.data:
            raise exceptions.ValidationError(dict(name='This field is required.'))

        if 'username' not in request.data:
            raise exceptions.ValidationError(dict(username='This field is required.'))

        track = cache.get('track', {})

        devicename = request.data['name']
        username = request.data['username'].lower()
        first_name = username.split('.')[0].title()

        track[devicename] = dict(
            time=time.time(),
            username=username,
            first_name=first_name,
        )
        cache.set('track', track)

        return Response(200)

    @action(detail=False, methods=['post'])
    def autoscan(self, request):
        if 'autoscan' not in request.data:
            raise exceptions.ValidationError(dict(autoscan='This field is required.'))

        cache.set('autoscan', request.data['autoscan'])
        return Response(200)

    @action(detail=True, methods=['post'])
    def printer3d(self, request, pk=None):
        printer3d = cache.get('printer3d', {})
        devicename = pk

        if devicename.startswith('ord'):
            status = request.data['result']['status']
            printer3d[devicename] = dict(
                progress=int(status['display_status']['progress'] * 100),
                #filename=status['print_stats']['filename'],
                state=status['idle_timeout']['state'],
            )
        elif devicename.startswith('p1s'):
            printer3d[devicename] = request.data
        elif devicename == 'prusa_xl':
            printer3d[devicename] = request.data

        cache.set('printer3d', printer3d)

        return Response(200)

    @action(detail=True, methods=['post'])
    def scanner3d(self, request, pk=None):
        scanner3d = cache.get('scanner3d', {})
        devicename = pk

        if devicename.startswith('raptorx1'):
            if 'status' not in request.data:
                raise exceptions.ValidationError(dict(status='This field is required.'))

            if 'card_number' not in request.data:
                raise exceptions.ValidationError(dict(card_number='This field is required.'))

            status = request.data['status']
            card_number = request.data['card_number']
            card = get_object_or_404(models.Card, card_number=card_number)
            user = card.user
            username = user.username
            first_name = user.member.preferred_name

            STATUSES = {
                'FREE': 'Free',
                'IN_USE': 'In Use',
            }

            scanner3d[devicename] = dict(
                time=time.time(),
                username=username,
                first_name=first_name,
                status=STATUSES[status],
            )

        cache.set('scanner3d', scanner3d)

        return Response(200)

    @action(detail=False, methods=['post'])
    def solar_data(self, request):
        solar = cache.get('solar', {})

        if 'user' not in request.data:
            raise exceptions.ValidationError(dict(user='This field is required.'))

        if 'power' not in request.data:
            raise exceptions.ValidationError(dict(power='This field is required.'))

        user = request.data['user']
        power = request.data['power']

        if 'users' not in solar:
            solar['users'] = {}

        solar['users'][user] = dict(power=int(power), time=time.time())

        total = 0
        for solar_user in solar['users'].values():
            if time.time() - solar_user['time'] < 1800:
                total += solar_user['power']
        solar['total'] = total

        cache.set('solar', solar)

        return Response(200)

    @action(detail=False, methods=['get', 'post'])
    def balloon_data(self, request):
        if request.method == 'POST':
            try:
                data = request.data['data']
                cache.set('balloon_data', data)

                try:
                    protoballoon = dict(last={})
                    protoballoon['last'] = data['positions'][0]
                    cache.set('protoballoon', protoballoon)
                except:
                    pass

                return Response(200)
            except KeyError:
                raise exceptions.ValidationError(dict(data='This field is required.'))
        else:  # GET
            data = cache.get('balloon_data', dict(stats={}, positions=[]))
            return Response(data)


class DrawingViewSet(Base, List, Create, Update):
    permission_classes = [IsAuthenticatedOrReadOnly]
    queryset = models.Drawing.objects.select_related('owner__member').order_by('-id')
    serializer_class = serializers.DrawingSerializer

    def perform_create(self, serializer):
        if 'image' not in self.request.data:
            raise exceptions.ValidationError(dict(image='This field is required.'))

        image_data_url = self.request.data['image']
        STATIC_FOLDER = 'data/static/'

        try:
            # remove data url prefix and decode
            _header, encoded = image_data_url.split(';base64,', 1)
            decoded_image = base64.b64decode(encoded)
            image_stream = io.BytesIO(decoded_image)
            pic = Image.open(image_stream)
        except (ValueError, binascii.Error, OSError):
            raise serializers.ValidationError(dict(non_field_errors='Invalid image file.'))

        logging.debug('Detected format: %s', pic.format)

        if pic.format == 'PNG':
            ext = '.png'
        else:
            raise serializers.ValidationError(dict(non_field_errors='Image must be a png.'))

        png_header = base64.b64decode('UF9TX0RfQw==').decode('utf-8')

        try:
            pic = pic.convert('RGBA')
            extracted_header = ''
            for i in range(len(png_header)):
                _r, _g, _b, a = pic.getpixel((i, 0))
                extracted_header += chr(a)

            if extracted_header != png_header:
                raise ValueError()

            for i in range(len(png_header)):
                r, g, b, _a = pic.getpixel((i, 0))
                pic.putpixel((i, 0), (r, g, b, 255))
        except (IndexError, TypeError, ValueError):
            raise serializers.ValidationError(dict(non_field_errors='Invalid png file.'))

        owner = self.request.user if self.request.user.is_authenticated else None
        drawing = serializer.save(owner=owner)

        pic = ImageOps.exif_transpose(pic)

        filename = 'drawing' + str(drawing.id).zfill(6) + ext
        pic.save(STATIC_FOLDER + filename)
        pic.save(STATIC_FOLDER + 'drawing.png')

        drawing.filename = filename
        drawing.save()

        utils.mqtt_publish('spaceport/drawing/new', filename)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        user = request.user

        if not user.is_authenticated:
            raise exceptions.NotAuthenticated()

        if not (is_admin_director(user) or instance.owner == user):
            raise exceptions.PermissionDenied()

        return super().update(request, *args, **kwargs)


class MemberCountViewSet(Base, List):
    permission_classes = [AllowAny]
    pagination_class = None
    serializer_class = serializers.MemberCountSerializer

    def get_queryset(self):
        return models.StatsMemberCount.objects.all()[::3]

class SignupCountViewSet(Base, List):
    permission_classes = [AllowAny]
    pagination_class = None
    queryset = models.StatsSignupCount.objects.all()
    serializer_class = serializers.SignupCountSerializer

class SpaceActivityViewSet(Base, List):
    permission_classes = [AllowAny]
    pagination_class = None
    queryset = models.StatsSpaceActivity.objects.all()
    serializer_class = serializers.SpaceActivitySerializer


class BackupViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny]

    def list(self, request):
        auth_header = request.META.get('HTTP_AUTHORIZATION', '')
        auth_token = auth_header.replace('Bearer ', '')

        backup_user = secrets.BACKUP_TOKENS.get(auth_token, None)
        if not backup_user:
            raise exceptions.PermissionDenied()

        logger.info('Backup - User: ' + backup_user['name'])
        backup_path = cache.get(backup_user['cache_key'], None)

        if not backup_path:
            logger.error('Backup not found')
            raise Http404

        if str(now().date()) not in backup_path:
            # sanity check - make sure it's actually today's backup
            msg = 'Today\'s backup not ready yet'
            logger.error(msg)
            return Response(msg, status=503)

        backup_root = Path(settings.BACKUP_FOLDER).resolve()
        try:
            backup_file = (backup_root / backup_path).resolve()
            backup_file.relative_to(backup_root)
        except (OSError, TypeError, ValueError, RuntimeError):
            raise Http404

        if not backup_file.is_file():
            logger.error('Backup file not found: %s', backup_file)
            raise Http404

        try:
            backup_stream = backup_file.open('rb')
        except OSError:
            logger.exception('Unable to open backup file: %s', backup_file)
            raise Http404

        cache.set(backup_user['name'], datetime.datetime.now())
        return FileResponse(
            backup_stream,
            as_attachment=True,
            filename=backup_file.name,
            content_type='application/gzip',
        )

    @action(detail=False, methods=['get'], permission_classes=[AllowMetadata | IsAdmin])
    def history(self, request):
        backup_stats = []
        for backup_user in secrets.BACKUP_TOKENS.values():
            download_time = cache.get(backup_user['name'], None)
            if download_time:
                time_delta = datetime.datetime.now() - download_time
                less_than_24h = bool(time_delta.days == 0)
            else:
                less_than_24h = False
            backup_stats.append(dict(
                backup_user=backup_user['name'],
                download_time=download_time,
                less_than_24h=less_than_24h,
            ))
        return Response(backup_stats)


class PasteView(views.APIView):
    permission_classes = [IsAuthenticatedOrReadOnly]

    def get(self, request):
        return Response(dict(paste=cache.get('paste', '')))

    def post(self, request):
        if 'paste' not in request.data:
            raise exceptions.ValidationError(dict(paste='This field is required.'))

        cache.set('paste', request.data['paste'][:20000])
        return Response(dict(paste=cache.get('paste', '')))


class HistoryViewSet(Base, List, Retrieve):
    permission_classes = [AllowMetadata | IsAdmin]
    serializer_class = serializers.HistorySerializer

    def get_queryset(self):
        queryset = models.HistoryIndex.objects

        exclude_system = self.request.query_params.get('exclude_system', '') == 'true'
        member_id = self.request.query_params.get('member_id', '')

        if exclude_system:
            queryset = queryset.filter(is_system=False)

        if member_id:
            queryset = queryset.filter(owner_id=member_id)

        queryset = queryset.order_by('-history_date')
        if self.action == 'list':
            queryset = queryset[:50]
        return queryset


class VettingViewSet(Base, List):
    permission_classes = [AllowMetadata | IsAdmin | IsVetter]
    serializer_class = serializers.VettingListMemberSerializer

    def get_queryset(self):
        queryset = models.Member.objects

        four_weeks_ago = utils.today_local_tz() - datetime.timedelta(days=28)
        queryset = queryset.filter(status__in=['Prepaid', 'Current', 'Due'])
        queryset = queryset.filter(paused_date__isnull=True)
        queryset = queryset.filter(vetted_date__isnull=True)
        queryset = queryset.filter(current_start_date__lte=four_weeks_ago)
        queryset = queryset.filter(orientation_date__isnull=False)

        return queryset.order_by('-id')  # sorted by newest for email links


class InterestViewSet(Base, Retrieve, Create):
    permission_classes = [AllowMetadata | IsAuthenticated, IsObjOwnerOrAdmin]
    queryset = models.Interest.objects.all()
    serializer_class = serializers.InterestSerializer

    def perform_create(self, serializer):
        user = self.request.user
        course = self.request.data['course']

        interest = models.Interest.objects.filter(user=user, course=course, satisfied_by__isnull=True)
        if interest.exists():
            raise exceptions.ValidationError(dict(non_field_errors='Already interested'))

        serializer.save(
            user=user,
            satisfied_by=None
        )

        utils_stats.calc_num_interested()


class ProtocoinViewSet(Base):
    @action(detail=False, methods=['post'], permission_classes=[AllowMetadata | IsAuthenticated])
    def spend_request(self, request):
        try:
            with transaction.atomic():
                source_user = self.request.user
                source_member = source_user.member

                training = None

                try:
                    balance = float(request.data['balance'])
                except KeyError:
                    raise exceptions.ValidationError(dict(balance='This field is required.'))
                except ValueError:
                    raise exceptions.ValidationError(dict(balance='Invalid number.'))

                try:
                    amount = float(request.data['amount'])
                except KeyError:
                    raise exceptions.ValidationError(dict(amount='This field is required.'))
                except ValueError:
                    raise exceptions.ValidationError(dict(amount='Invalid number.'))

                try:
                    category = str(request.data['category'])
                except KeyError:
                    raise exceptions.ValidationError(dict(category='This field is required.'))
                if category not in ['Consumables', 'Donation', 'OnAcct']:
                    raise exceptions.ValidationError(dict(category='Invalid category.'))

                if category == 'OnAcct':
                    try:
                        training_id = int(request.data['training'])
                    except KeyError:
                        raise exceptions.ValidationError(dict(training='This field is required.'))
                    except ValueError:
                        raise exceptions.ValidationError(dict(training='Invalid number.'))

                    training = get_object_or_404(models.Training, id=training_id)

                    if not training.session:
                        raise exceptions.ValidationError(dict(training='Invalid session.'))

                    if training.session.is_cancelled:
                        raise exceptions.ValidationError(dict(training='Class is cancelled.'))

                    if training.paid_date:
                        raise exceptions.ValidationError(dict(training='Already paid.'))

                    if training.session.cost != amount:
                        msg = 'Protocoin training payment amount mismatch:\n' + str(request.data.dict())
                        utils.alert_tanner(msg)
                        raise exceptions.ValidationError(dict(training='Class cost doesn\'t match amount.'))

                memo = str(request.data.get('memo', ''))

                # also prevents negative spending
                if amount < 0.05:
                    raise exceptions.ValidationError(dict(amount='Amount too small.'))

                source_user_balance = source_user.transactions.aggregate(Sum('protocoin'))['protocoin__sum'] or 0
                source_user_balance = float(source_user_balance)

                if abs(source_user_balance - balance) > 0.01:  # stupid https://docs.djangoproject.com/en/4.2/ref/databases/#decimal-handling
                    raise exceptions.ValidationError(dict(balance='Incorrect current balance. Try refreshing the page.'))

                if source_user_balance + 0.001 < amount:
                    raise exceptions.ValidationError(dict(amount='Insufficient funds.'))

                if training:
                    tx_memo = 'Protocoin - Transaction spent ₱ {} on {}, session: {}, training: {}'.format(
                        amount,
                        training.session.course.name,
                        str(training.session.id),
                        str(training.id),
                    )
                else:
                    tx_memo = 'Protocoin - Transaction spent ₱ {} on {}{}'.format(
                        amount,
                        category,
                        ', memo: ' + memo if memo else ''
                    )

                tx = models.Transaction.objects.create(
                    user=source_user,
                    protocoin=-amount,
                    amount=0,
                    number_of_membership_months=0,
                    account_type='Protocoin',
                    category=category,
                    info_source='System',
                    memo=tx_memo,
                )
                utils.log_transaction(tx)

                if training:
                    if training.attendance_status == 'Waiting for payment':
                        training.attendance_status = 'Confirmed'
                    training.paid_date = utils.today_local_tz()
                    training.save()

                return Response(200)
        except OperationalError:
            self.spend_request(request)

    @action(detail=False, methods=['post'], permission_classes=[AllowMetadata | IsAuthenticated])
    def send_to_member(self, request):
        try:
            with transaction.atomic():
                source_user = self.request.user
                source_member = source_user.member

                try:
                    member_id = int(request.data['member_id'])
                except KeyError:
                    raise exceptions.ValidationError(dict(member_id='This field is required.'))
                except ValueError:
                    raise exceptions.ValidationError(dict(member_id='Invalid number.'))

                try:
                    balance = float(request.data['balance'])
                except KeyError:
                    raise exceptions.ValidationError(dict(balance='This field is required.'))
                except ValueError:
                    raise exceptions.ValidationError(dict(balance='Invalid number.'))

                try:
                    amount = float(request.data['amount'])
                except KeyError:
                    raise exceptions.ValidationError(dict(amount='This field is required.'))
                except ValueError:
                    raise exceptions.ValidationError(dict(amount='Invalid number.'))

                user_memo = request.data.get('memo', '')

                # also prevents negative spending
                if amount < 1.00:
                    raise exceptions.ValidationError(dict(amount='Amount too small.'))


                if member_id == source_member.id:
                    raise exceptions.ValidationError(dict(member_id='Unable to send to self.'))

                destination_member = get_object_or_404(models.Member, id=member_id)
                destination_user = destination_member.user

                source_user_balance = source_user.transactions.aggregate(Sum('protocoin'))['protocoin__sum'] or 0
                source_user_balance = float(source_user_balance)

                if abs(source_user_balance - balance) > 0.01:  # stupid https://docs.djangoproject.com/en/4.2/ref/databases/#decimal-handling
                    raise exceptions.ValidationError(dict(balance='Incorrect current balance. Try refreshing the page.'))

                if source_user_balance + 0.001 < amount:
                    raise exceptions.ValidationError(dict(amount='Insufficient funds.'))

                source_delta = -amount
                destination_delta = amount

                memo = 'Protocoin - Transaction {} ({}) sent ₱ {} to {} ({})'.format(
                    source_member.preferred_name + ' ' + source_member.last_name,
                    source_member.id,
                    amount,
                    destination_member.preferred_name + ' ' + destination_member.last_name,
                    destination_member.id,
                )

                if user_memo:
                    memo += ', memo: ' + user_memo

                tx = models.Transaction.objects.create(
                    user=source_user,
                    protocoin=source_delta,
                    amount=0,
                    number_of_membership_months=0,
                    account_type='Protocoin',
                    category='Other',
                    info_source='System',
                    memo=memo,
                )
                utils.log_transaction(tx)

                tx = models.Transaction.objects.create(
                    user=destination_user,
                    protocoin=destination_delta,
                    amount=0,
                    number_of_membership_months=0,
                    account_type='Protocoin',
                    category='Other',
                    info_source='System',
                    memo=memo,
                )
                utils.log_transaction(tx)

                return Response(200)
        except OperationalError:
            self.send_to_member(request)

    def get_sessions_teaching(self, user):
        two_hours_ago = now() - datetime.timedelta(hours=2)
        in_two_hours = now() + datetime.timedelta(hours=2)

        current_classes = models.Session.objects.exclude(
            course__in=[317, 413, 273, 478],
        ).exclude(
            course__tags='Event',
        ).exclude(
            course__tags__contains='Outing',
        ).filter(
            is_cancelled=False,
            datetime__gte=two_hours_ago,
            datetime__lte=in_two_hours,
            instructor=user,
        )

        return current_classes


    @action(detail=True, methods=['get'], permission_classes=[AllowAny])
    def card_vend_balance(self, request, pk=None):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.VEND_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.VEND_API_TOKEN):
            raise exceptions.PermissionDenied()

        source_card = get_object_or_404(models.Card, card_number=pk)
        source_user = source_card.user

        sessions_teaching = self.get_sessions_teaching(source_user)

        if sessions_teaching:
            logging.info('Current instructor %s balance scan.', source_user.member)
            res = dict(
                balance=5.0,
                first_name='INSTRUCTOR FREE'
            )
        else:
            user_balance = source_user.transactions.aggregate(Sum('protocoin'))['protocoin__sum'] or 0
            user_balance = round(float(user_balance), 2)

            res = dict(
                balance=user_balance,
                first_name=source_user.member.preferred_name,
            )

        return Response(res)

    @action(detail=False, methods=['get'], permission_classes=[AllowAny])
    def printer_balance(self, request, pk=None):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.PRINTER_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.PRINTER_API_TOKEN):
            raise exceptions.PermissionDenied()

        track = cache.get('track', {})
        track_graphics_computer = track.get('ARTEMUS', None)

        if not track_graphics_computer:
            return Response(200)

        track_username = track_graphics_computer['username']
        track_time = track_graphics_computer['time']

        try:
            source_user = User.objects.get(username__istartswith=track_username)
        except User.DoesNotExist:
            return Response(200)

        if time.time() - track_time > 10:
            return Response(200)

        user_balance = source_user.transactions.aggregate(Sum('protocoin'))['protocoin__sum'] or 0
        user_balance = round(float(user_balance), 2)

        res = dict(
            balance=user_balance,
            first_name=source_user.member.preferred_name,
        )
        return Response(res)

    @action(detail=True, methods=['post'], permission_classes=[AllowAny])
    def card_vend_request(self, request, pk=None):
        try:
            with transaction.atomic():
                auth_token = request.META.get('HTTP_AUTHORIZATION', '')
                if not secrets.VEND_API_TOKEN:
                    return HttpResponse(status=503)
                if not constant_time_compare(auth_token, 'Bearer ' + secrets.VEND_API_TOKEN):
                    raise exceptions.PermissionDenied()

                source_card = get_object_or_404(models.Card, card_number=pk)
                source_user = source_card.user

                machine = request.data.get('machine', 'unknown')

                try:
                    number = request.data['number']
                except KeyError:
                    raise exceptions.ValidationError(dict(number='This field is required.'))

                try:
                    balance = float(request.data['balance'])
                except KeyError:
                    raise exceptions.ValidationError(dict(balance='This field is required.'))
                except ValueError:
                    raise exceptions.ValidationError(dict(balance='Invalid number.'))

                try:
                    amount = float(request.data['amount'])
                except KeyError:
                    raise exceptions.ValidationError(dict(amount='This field is required.'))
                except ValueError:
                    raise exceptions.ValidationError(dict(amount='Invalid number.'))

                # also prevents negative spending
                if amount < 0.05:
                    raise exceptions.ValidationError(dict(amount='Amount too small.'))


                # check for instructor teaching comp
                sessions_teaching = self.get_sessions_teaching(source_user)

                if sessions_teaching:
                    session = sessions_teaching.first()
                    creation = session.history.earliest().history_date
                    age = (now() - creation).days
                    msg = 'Instructor {} comp vend, machine: {}, amount: {}, number: {}, course: {}, students: {}, created: {} days ago, class:\nhttps://my.protospace.ca/classes/{}'.format(
                        str(source_user),
                        machine,
                        amount,
                        number,
                        session.course.name,
                        session.students.count(),
                        age,
                        session.id,
                    )
                    utils.alert_tanner(msg)
                    logging.info(msg)

                    return Response(200)


                source_user_balance = source_user.transactions.aggregate(Sum('protocoin'))['protocoin__sum'] or 0
                source_user_balance = float(source_user_balance)

                if abs(source_user_balance - balance) > 0.01:  # stupid https://docs.djangoproject.com/en/4.2/ref/databases/#decimal-handling
                    raise exceptions.ValidationError(dict(balance='Incorrect current balance. Try refreshing the page.'))

                if source_user_balance + 0.001 < amount:
                    raise exceptions.ValidationError(dict(amount='Insufficient funds.'))

                source_delta = -amount

                memo = 'Protocoin - Purchase spent ₱ {} on {} vending machine item #{}'.format(
                    amount,
                    machine,
                    number,
                )

                tx = models.Transaction.objects.create(
                    user=source_user,
                    protocoin=source_delta,
                    amount=0,
                    number_of_membership_months=0,
                    account_type='Protocoin',
                    category='Snacks',
                    info_source='System',
                    memo=memo,
                )
                utils.log_transaction(tx)

                return Response(200)
        except OperationalError:
            self.card_vend_request(request, pk)

    @action(detail=False, methods=['get'], permission_classes=[AllowAny])
    def transactions(self, request):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.PROTOVAC_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.PROTOVAC_TOKEN):
            raise exceptions.PermissionDenied()

        transactions = models.Transaction.objects.exclude(protocoin=0).order_by('-date', '-id')
        total_protocoin = transactions.aggregate(Sum('protocoin'))['protocoin__sum'] or 0

        serializer = serializers.ProtocoinTransactionSerializer(transactions, many=True)

        res = dict(
            total_protocoin=total_protocoin,
            transactions=serializer.data,
        )
        return Response(res)

    @action(detail=False, methods=['post'], permission_classes=[AllowAny])
    def printer_report(self, request, pk=None):
        try:
            with transaction.atomic():
                auth_token = request.META.get('HTTP_AUTHORIZATION', '')
                if not secrets.PRINTER_API_TOKEN:
                    return HttpResponse(status=503)
                if not constant_time_compare(auth_token, 'Bearer ' + secrets.PRINTER_API_TOKEN):
                    raise exceptions.PermissionDenied()

                # {'job_name': 'download.png', 'uuid': '6abbad4d-dda3-4954-b4f1-ac77933a0562', 'timestamp': '20230211173624',
                # 'job_status': '0', 'user_name': 'Tanner.Collin', 'source': '1', 'paper_name': 'Plain Paper', 'paper_sqi': '356', 'ink_ul': '54'}

                job_uuid = request.data['uuid']
                username = request.data['user_name']

                logging.info('New printer job UUID: %s, username: %s', str(job_uuid), str(username))

                if not job_uuid:
                    msg = 'Missing job UUID, aborting.'
                    utils.alert_tanner(msg)
                    logger.error(msg)
                    return Response(200)

                tx = models.Transaction.objects.filter(reference_number=job_uuid)
                if tx.exists():
                    msg = 'Job {}: already billed for in transaction {}, aborting.'.format(job_uuid, tx[0].id)
                    utils.alert_tanner(msg)
                    logger.error(msg)
                    return Response(200)

                # status 0 = complete
                # status 3 = cancelled

                is_completed = request.data['job_status'] == '0'
                is_print = request.data['source'] == '1'

                if not is_completed:
                    msg = 'Job {} user {}: not complete, aborting.'.format(job_uuid, username)
                    utils.alert_tanner(msg)
                    logger.error(msg)
                    return Response(200)

                if not is_print:
                    msg = 'Job {} user {}: not a print, aborting.'.format(job_uuid, username)
                    utils.alert_tanner(msg)
                    logger.error(msg)
                    return Response(200)

                # https://www.wolframalpha.com/input?i=%28%241%2C399.95+*+1.05%29+%2F+%28775+mL+*+8%29
                INK_PROTOCOIN_PER_ML = 0.24

                DEFAULT_PAPER_PROTOCOIN_PER_M = 2.68
                PROTOCOIN_PER_PRINT = 1.0

                total_cost = PROTOCOIN_PER_PRINT
                logging.info('    Fixed cost: %s', str(PROTOCOIN_PER_PRINT))

                microliters = float(request.data['ink_ul'])
                millilitres = microliters / 1000.0
                cost = millilitres * INK_PROTOCOIN_PER_ML
                total_cost += cost
                logging.info('    %s ul ink cost: %s', str(microliters), str(cost))

                PAPER_COSTS = {
                    # https://www.wolframalpha.com/input?i=%28%24124.64+*+1.05%29+%2F+%2842+inch+*+150+feet%29+to+CA%24%2Fm%5E2
                    'Plain Paper': 2.68,
                    # https://www.wolframalpha.com/input?i=%28%24294.85+*+1.05%29+%2F+%2836+inch+*+100+feet%29+to+CA%24%2Fm%5E2
                    'Photo Gloss Paper': 11.11,
                    'HP Universal Instant-dry Photo Semi-Gloss': 11.11,
                    'HP Universal Instant-dry Photo Gloss': 11.11,
                    'HP Premium Instant-dry Photo Gloss': 11.11,
                    'HP Premium Instant-dry Photo Satin': 11.11,
                    # https://www.wolframalpha.com/input?i=%28%24266.00+*+1.05%29+%2F+%2844+inch+*+40+feet%29+to+CA%24%2Fm%5E2
                    'Adhesive Polypropylene Matte': 20.50,
                }

                paper_name = request.data['paper_name']
                squareinches = float(request.data['paper_sqi'])
                squaremetres = squareinches / 1550.0

                try:
                    cost = squaremetres * PAPER_COSTS[paper_name]
                except KeyError:
                    cost = squaremetres * DEFAULT_PAPER_PROTOCOIN_PER_M
                    msg = 'Job {}: unknown paper name: {}'.format(job_uuid, paper_name)
                    utils.alert_tanner(msg)
                    logger.info(msg)

                total_cost += cost
                logging.info('    %s sqi %s cost: %s', str(squareinches), paper_name, str(cost))

                total_cost = round(total_cost, 2)

                logging.info('Total cost: %s protocoin', str(total_cost))

                if not username:
                    logging.info('Username data missing, using track data...')

                    track = cache.get('track', {})
                    try:
                        if time.time() - track['ARTEMUS']['time'] < 20*60:  # 20 minutes
                            username = track['ARTEMUS']['username']
                            logging.info('Found track username: %s', username)
                    except:
                        logging.info('Unable to derive username from track.')

                if not username:
                    msg = 'Job {}: missing username, aborting. Cost: {}'.format(job_uuid, str(total_cost))
                    utils.alert_tanner(msg)
                    logger.error(msg)
                    return Response(200)

                try:
                    user = User.objects.get(username__istartswith=username)
                except User.DoesNotExist:
                    msg = 'Job {}: unable to find username {}, aborting. Cost: {}'.format(job_uuid, username, str(total_cost))
                    utils.alert_tanner(msg)
                    logger.error(msg)
                    return Response(200)

                if user.username == 'tanner.collin' and 'debug' in request.data['job_name'].lower():
                    msg = 'Job {}: test print for {}, aborting. Cost: {}'.format(job_uuid, username, str(total_cost))
                    utils.alert_tanner(msg)
                    logger.info(msg)
                    return Response(200)

                memo = 'Protocoin - Purchase spent ₱ {} printing {}'.format(
                    total_cost,
                    request.data['job_name'][:100],
                )

                tx = models.Transaction.objects.create(
                    user=user,
                    protocoin=-total_cost,
                    amount=0,
                    number_of_membership_months=0,
                    account_type='Protocoin',
                    category='Consumables',
                    info_source='System',
                    reference_number=job_uuid,
                    memo=memo,
                )
                utils.log_transaction(tx)

                track = cache.get('track', {})

                devicename = 'LASTLARGEPRINT'
                first_name = username.split('.')[0].title()

                track[devicename] = dict(
                    time=time.time(),
                    username=username,
                    first_name=first_name,
                )
                cache.set('track', track)

                return Response(200)
        except OperationalError:
            self.printer_report(request, pk)

    @action(detail=False, methods=['post'], permission_classes=[AllowAny])
    def cups_printer_report(self, request, pk=None):
        try:
            with transaction.atomic():
                auth_token = request.META.get('HTTP_AUTHORIZATION', '')
                if not secrets.PRINTER_API_TOKEN:
                    return HttpResponse(status=503)
                if not constant_time_compare(auth_token, 'Bearer ' + secrets.PRINTER_API_TOKEN):
                    raise exceptions.PermissionDenied()

                # {'job_id': '17', 'user': 'Tanner.Collin', 'title': 'test', 'printer': 'EpsonRAW', 'copies': '1'}

                job_id = request.data.get('job_id', '')
                username = request.data.get('user', '')
                printer = request.data.get('printer', 'unknown-printer')
                try:
                    copies = int(request.data.get('copies', '1'))
                except ValueError:
                    copies = 1

                logging.info('New %s printer job UUID: %s, username: %s', str(printer), str(job_id), str(username))

                if not job_id:
                    msg = 'Missing job ID, aborting.'
                    utils.alert_tanner(msg)
                    raise exceptions.ValidationError(dict(job_id='This field is required.'))

                if not username:
                    msg = 'Job {}: missing username, aborting.'.format(job_id)
                    utils.alert_tanner(msg)
                    raise exceptions.ValidationError(dict(username='This field is required.'))

                reference = 'cups-' + printer + '-' + job_id

                tx = models.Transaction.objects.filter(reference_number=reference)
                if tx.exists():
                    msg = 'Job {}: already billed for in transaction {}, aborting.'.format(job_id, tx[0].id)
                    utils.alert_tanner(msg)
                    raise exceptions.ValidationError(dict(non_field_errors=msg))


                PROTOCOIN_PER_PRINT = 3.0

                total_cost = PROTOCOIN_PER_PRINT * copies
                logging.info('    Fixed cost: %s * %s', str(PROTOCOIN_PER_PRINT), str(copies))

                total_cost = round(total_cost, 2)

                logging.info('Total cost: %s protocoin', str(total_cost))


                try:
                    user = User.objects.get(username__istartswith=username)
                except User.DoesNotExist:
                    msg = 'Job {}: unable to find username {}, aborting. Cost: {}'.format(job_id, username, str(total_cost))
                    utils.alert_tanner(msg)
                    raise exceptions.ValidationError(dict(non_field_errors=msg))

                memo = 'Protocoin - Purchase spent ₱ {} {} printing {}'.format(
                    total_cost,
                    printer,
                    request.data.get('title', '')[:100],
                )

                tx = models.Transaction.objects.create(
                    user=user,
                    protocoin=-total_cost,
                    amount=0,
                    number_of_membership_months=0,
                    account_type='Protocoin',
                    category='Consumables',
                    info_source='System',
                    reference_number=reference,
                    memo=memo,
                )
                utils.log_transaction(tx)

                track = cache.get('track', {})

                devicename = 'LAST' + printer + 'PRINT'
                devicename = devicename.upper()
                first_name = username.split('.')[0].title()

                track[devicename] = dict(
                    time=time.time(),
                    username=username,
                    first_name=first_name,
                )
                cache.set('track', track)

                return Response(200)
        except OperationalError:
            self.cups_printer_report(request, pk)


class PinballViewSet(Base):
    @action(detail=False, methods=['post'], permission_classes=[AllowAny])
    def score(self, request):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.PINBALL_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.PINBALL_API_TOKEN):
            raise exceptions.PermissionDenied()

        card_number = request.data.get('card_number', None)

        if card_number:
            card = get_object_or_404(models.Card, card_number=card_number)
            user = card.user
        else:
            user = None

        try:
            game_id = int(request.data['game_id'])
        except KeyError:
            raise exceptions.ValidationError(dict(game_id='This field is required.'))
        except ValueError:
            raise exceptions.ValidationError(dict(game_id='Invalid number.'))

        try:
            player = int(request.data['player'])
        except KeyError:
            raise exceptions.ValidationError(dict(player='This field is required.'))
        except ValueError:
            raise exceptions.ValidationError(dict(player='Invalid number.'))

        try:
            score = int(request.data['score'])
        except KeyError:
            raise exceptions.ValidationError(dict(score='This field is required.'))
        except ValueError:
            raise exceptions.ValidationError(dict(score='Invalid number.'))

        if score % 10:
            raise exceptions.ValidationError(dict(score='Score must end in a 0.'))

        _ = models.PinballScore.objects.update_or_create(
            game_id=game_id,
            player=player,
            defaults=dict(
                user=user,
                score=score,
                finished_at=now(),
            ),
        )

        return Response(200)

    @action(detail=True, methods=['get'], permission_classes=[AllowAny])
    def get_name(self, request, pk=None):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.PINBALL_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.PINBALL_API_TOKEN):
            raise exceptions.PermissionDenied()

        def get_favourite_drink(member):
            if member.allow_last_scanned is False:
                return 'Slug-O-Cola'
            drinks = {
                # max drink length 11 chars
                '1': 'Coke',
                '2': 'Coke Zero',
                '3': 'Root Beer',
                '4': 'Iced Tea',
                '5': 'Crush Pop',
                '6': 'Dr. Pepper',
                '7': 'Arizona Tea',
                '8': 'Mystery Pop',
            }
            txs = member.user.transactions
            memos = list(txs.filter(category='Snacks', memo__contains='pop vending machine').values_list('memo'))
            favs = sorted(memos, key=memos.count, reverse=True)
            if len(favs) < 10:
                return 'can of Pop'
            favourite_number = favs[0][0][-1]
            return drinks[favourite_number]

        card = get_object_or_404(models.Card, card_number=pk)
        member = card.user.member
        name = member.preferred_name + ' ' + member.last_name[0]

        favourite_drink = get_favourite_drink(member)

        logging.info('%s pinball scan, favourite drink: %s', name, favourite_drink)

        res = dict(
            name=name,
            drink=favourite_drink,
        )
        return Response(res)

    @action(detail=False, methods=['get'], permission_classes=[AllowMetadata | IsProtospaceIP])
    def high_scores(self, request):
        members = models.Member.objects.all()
        members = members.annotate(
            pinball_score=Max('user__scores__score', filter=Q(user__scores__id__gte=6720)),
        ).exclude(pinball_score__isnull=True).order_by('-pinball_score')

        scores = []

        for member in members:
            scores.append(dict(
                name=member.preferred_name + ' ' + member.last_name[0],
                score=member.pinball_score,
                member_id=member.id,
            ))

        return Response(scores)

    @action(detail=False, methods=['get'], permission_classes=[AllowMetadata | IsProtospaceIP])
    def monthly_high_scores(self, request):
        now = utils.now_local_tz()
        current_month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        members = models.Member.objects.all()
        members = members.annotate(
            pinball_score=Max('user__scores__score', filter=Q(user__scores__finished_at__gte=current_month_start)),
        ).exclude(pinball_score__isnull=True).order_by('-pinball_score')

        scores = []

        for member in members:
            scores.append(dict(
                name=member.preferred_name + ' ' + member.last_name[0],
                score=member.pinball_score,
                member_id=member.id,
            ))

        return Response(scores)


class HostingViewSet(Base):
    @action(detail=False, methods=['post'], permission_classes=[AllowAny])
    def offer(self, request):
        auth_token = request.META.get('HTTP_AUTHORIZATION', '')
        if not secrets.VANGUARD_API_TOKEN:
            return HttpResponse(status=503)
        if not constant_time_compare(auth_token, 'Bearer ' + secrets.VANGUARD_API_TOKEN):
            raise exceptions.PermissionDenied()

        try:
            member_id = int(request.data['member_id'])
        except KeyError:
            raise exceptions.ValidationError(dict(game_id='This field is required.'))
        except ValueError:
            raise exceptions.ValidationError(dict(game_id='Invalid number.'))

        try:
            hours = int(request.data['hours'])
        except KeyError:
            raise exceptions.ValidationError(dict(player='This field is required.'))
        except ValueError:
            raise exceptions.ValidationError(dict(player='Invalid number.'))

        hosting_member = get_object_or_404(models.Member, id=member_id)
        hosting_user = hosting_member.user

        logging.info('Hosting offer from %s %s for %s hours', hosting_member.preferred_name, hosting_member.last_name, hours)

        try:
            current_hosting = models.Hosting.objects.get(user=hosting_user, finished_at__gte=now())
            logging.info('Current hosting by member: %s', current_hosting)
            new_end = now() + datetime.timedelta(hours=hours)
            new_delta = new_end - current_hosting.started_at
            new_hours = new_delta.seconds / 3600

            logging.info(
                'Hosting %s from %s is still going, updating hours from %s to %s.',
                current_hosting.id,
                current_hosting.started_at,
                current_hosting.hours,
                new_hours
            )

            current_hosting.finished_at = new_end
            current_hosting.hours = new_hours
            current_hosting.save()

        except models.Hosting.DoesNotExist:
            h = models.Hosting.objects.create(
                user=hosting_user,
                hours=hours,
                finished_at=now() + datetime.timedelta(hours=hours),
            )

            logging.info('No current hosting for that user, new hosting #%s created.', h.id)

            try:  # TODO: remove try / except
                # send a message to Spacebar
                message = '{} just offered to host for {} hours from now until {}!'.format(
                    hosting_user.member.preferred_name,
                    hours,
                    h.finished_at.astimezone(utils.DISPLAY_TZ).strftime('%-I:%M %p, %b %d'),
                )
                if hosting_user.member.discourse_username:
                    message += ' Tag @{} here to get their attention.'.format(
                        hosting_user.member.discourse_username,
                    )
                utils.spaceporter_host(message)
            except:
                pass

        # update "open until" time
        hosting = models.Hosting.objects.order_by('-finished_at').first()
        closing = dict(
            time=hosting.finished_at.timestamp(),
            time_str=hosting.finished_at.astimezone(utils.DISPLAY_TZ).strftime('%-I:%M %p'),
            first_name=hosting.user.member.preferred_name,
        )
        cache.set('closing', closing)

        return Response(200)

    @action(detail=False, methods=['get'], permission_classes=[AllowMetadata | IsProtospaceIP])
    def high_scores(self, request):
        members = models.Member.objects.all()
        members = members.annotate(
            hosting_hours=Sum('user__hosting__hours'),
        ).exclude(hosting_hours__isnull=True).order_by('-hosting_hours')

        hours = []

        for member in members:
            hours.append(dict(
                name=member.preferred_name + ' ' + member.last_name[0],
                hours=member.hosting_hours,
                member_id=member.id,
            ))

        return Response(hours)

    @action(detail=False, methods=['get'], permission_classes=[AllowMetadata | IsProtospaceIP])
    def monthly_high_scores(self, request):
        now = utils.now_local_tz()
        current_month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        members = models.Member.objects.all()
        members = members.annotate(
            hosting_hours=Sum('user__hosting__hours', filter=Q(user__hosting__finished_at__gte=current_month_start)),
        ).exclude(hosting_hours__isnull=True).order_by('-hosting_hours')

        scores = []

        for member in members:
            scores.append(dict(
                name=member.preferred_name + ' ' + member.last_name[0],
                hours=member.hosting_hours,
                member_id=member.id,
            ))

        return Response(scores)


class SignupHelperViewSet(Base):
    @action(detail=False, methods=['get'], permission_classes=[AllowMetadata | IsProtospaceIP])
    def high_scores(self, request):
        members = models.Member.objects.all()
        members = members.annotate(
            signups=Count('user__signed_up', filter=Q(user__signed_up__status__in=['Current', 'Prepaid']), distinct=True),
            #signups=Count('user__signed_up', filter=Q(user__signed_up__user__transactions__isnull=False), distinct=True),
        ).exclude(signups=0).order_by('-signups')

        helpers = []

        for member in members:
            helpers.append(dict(
                name=member.preferred_name + ' ' + member.last_name[0],
                signups=member.signups,
                member_id=member.id,
            ))

        return Response(helpers)


class TodoViewSet(viewsets.ViewSet):
    @action(detail=False, methods=['get'], permission_classes=[AllowAny])
    def tasks(self, request):
        try:
            project = request.query_params['project']
        except KeyError:
            raise exceptions.ValidationError(dict(project='This field is required.'))

        try:
            tasks = utils_todo.get_task_list(project)
            return Response(tasks)
        except Exception as e:
            logger.exception('Problem getting tasks: {} - {}'.format(e.__class__.__name__, str(e)))
            raise exceptions.ValidationError(dict(non_field_errors=str(e)))

    @action(detail=False, methods=['post'], permission_classes=[AllowAny])
    def out_of_stock(self, request):
        try:
            item = request.data['item']
        except KeyError:
            raise exceptions.ValidationError(dict(item='This field is required.'))

        try:
            utils_todo.add_task_or_bump('Consumables', item)
            return Response(200)
        except Exception as e:
            logger.exception('Problem adding task: {} - {}'.format(e.__class__.__name__, str(e)))
            raise exceptions.ValidationError(dict(non_field_errors=str(e)))


class MinecraftViewSet(viewsets.ViewSet):
    permission_classes = [AllowMetadata | IsAuthenticated]

    @action(detail=False, methods=['post'])
    def whitelist(self, request):
        try:
            name = request.data['name']
        except KeyError:
            raise exceptions.ValidationError(dict(name='This field is required.'))

        if not isinstance(name, str) or not name.strip():
            raise exceptions.ValidationError(dict(name='Enter a valid Minecraft player name.'))

        if not secrets.PROTOCRAFT_URL:
            return Response(
                {'non_field_errors': ['Minecraft integration is not configured.']},
                status=drfstatus.HTTP_503_SERVICE_UNAVAILABLE,
            )

        url = secrets.PROTOCRAFT_URL.rstrip('/') + '/whitelist'
        headers = {}
        if secrets.PROTOCRAFT_KEY:
            headers['Authorization'] = 'Bearer ' + secrets.PROTOCRAFT_KEY

        logger.info('Protocraft whitelist request: POST %s with name=%s', url, name.strip())
        try:
            proto_response = requests.post(
                url,
                data={'name': name.strip()},
                headers=headers,
                timeout=10,
            )
        except requests.RequestException as e:
            logger.exception('Problem calling Protocraft: {} - {}'.format(e.__class__.__name__, str(e)))
            return Response(
                {'non_field_errors': ['Could not contact the Minecraft server.']},
                status=drfstatus.HTTP_502_BAD_GATEWAY,
            )

        try:
            result = proto_response.json()
        except ValueError:
            result = {'detail': proto_response.text or 'Minecraft server returned an invalid response.'}

        logger.info(
            'Protocraft whitelist response: status=%s body=%s',
            proto_response.status_code,
            result,
        )
        response_status = proto_response.status_code
        command_result = result.get('result') if isinstance(result, dict) else None

        if isinstance(command_result, str):
            if command_result == '':
                logger.warning('Protocraft returned an empty result for player %s', name.strip())
                raise exceptions.ValidationError(dict(name='Player already whitelisted'))
            if 'no player was found' in command_result.lower():
                logger.warning('Protocraft could not find the Minecraft player: %s', command_result)
                raise exceptions.ValidationError(dict(name=command_result))

        if response_status >= 500:
            response_status = drfstatus.HTTP_502_BAD_GATEWAY
        if response_status >= 400:
            if isinstance(result, dict):
                error_message = (
                    result.get('error')
                    or result.get('detail')
                    or result.get('non_field_errors')
                    or 'Minecraft server request failed.'
                )
            else:
                error_message = result or 'Minecraft server request failed.'
            if not isinstance(error_message, list):
                error_message = [error_message]
            raise exceptions.ValidationError(dict(non_field_errors=error_message))
        return Response(result, status=response_status)


class StorageSpaceViewSet(Base, List, Retrieve, Update):
    permission_classes = [AllowMetadata | IsAuthenticated, IsAdminOrReadOnly]
    queryset = models.StorageSpace.objects.all().select_related('user__member').order_by('id')

    def get_serializer_class(self):
        if is_admin_director(self.request.user) and self.action != 'list':
            return serializers.AdminStorageSpaceSerializer
        elif self.request.user.member.vetted_date:
            return serializers.StorageSpaceSerializer
        else:
            return serializers.UnvettedStorageSpaceSerializer

    @action(detail=False, methods=['get'], permission_classes=[])
    def available(self, request):
        return Response([])

    @action(detail=False, methods=['post'], permission_classes=[AllowMetadata | IsAuthenticated])
    def claim(self, request):
        user = self.request.user

        if user.storage.count() >= 2:
            raise exceptions.ValidationError(dict(shelf_id='Can only claim up to two shelves.'))

        try:
            shelf_id = str(request.data['shelf_id']).upper()
        except KeyError:
            raise exceptions.ValidationError(dict(shelf_id='This field is required.'))

        try:
            storage = models.StorageSpace.objects.get(shelf_id=shelf_id)
        except models.StorageSpace.DoesNotExist:
            raise exceptions.ValidationError(dict(shelf_id='Shelf ID not found.'))

        if storage.classification not in ['SHELF', 'SHELF-PLUS', 'SHELF-MINUS', 'TOP']:
            raise exceptions.ValidationError(dict(shelf_id='Not a regular member shelf. Please see a Director.'))

        if storage.user:
            owner_name = storage.user.member.preferred_name
            three_months_ago = utils.today_local_tz() - datetime.timedelta(days=89)  # 1 day slack from the UI
            owner_paused_date = storage.user.member.paused_date
            owner_long_expired = owner_paused_date and owner_paused_date <= three_months_ago

            if not owner_long_expired:
                raise exceptions.ValidationError(dict(shelf_id='Shelf already belongs to {}.'.format(owner_name)))

        if user.member.paused_date:
            raise exceptions.ValidationError(dict(shelf_id='Only active members can claim shelves.'))

        if not user.member.vetted_date:
            raise exceptions.ValidationError(dict(shelf_id='Only vetted members can claim shelves.'))

        if user.member.status == 'Overdue':
            raise exceptions.ValidationError(dict(shelf_id='Must be current on dues to claim a shelf.'))

        storage.user = user
        storage.save()

        return Response(200)

    @action(detail=False, methods=['post'], permission_classes=[AllowMetadata | IsAuthenticated])
    def release(self, request):
        user = self.request.user

        try:
            shelf_id = str(request.data['shelf_id']).upper()
        except KeyError:
            raise exceptions.ValidationError(dict(shelf_id='This field is required.'))

        try:
            storage = models.StorageSpace.objects.get(shelf_id=shelf_id)
        except models.StorageSpace.DoesNotExist:
            raise exceptions.ValidationError(dict(shelf_id='Shelf ID not found.'))

        if not storage.user or storage.user.id != user.id:
            raise exceptions.ValidationError(dict(shelf_id='Shelf does not belong to you.'))

        storage.user = None
        storage.save()

        return Response(200)


class RegistrationView(RegisterView):
    serializer_class = serializers.MyRegisterSerializer
    throttle_classes = [LoggingThrottle, RegistrationIPThrottle]

class PasswordChangeView(PasswordChangeView):
    permission_classes = [AllowMetadata | IsAuthenticated]
    serializer_class = serializers.MyPasswordChangeSerializer
    throttle_classes = [LoggingThrottle, PasswordChangeUserThrottle]

class PasswordResetView(PasswordResetView):
    serializer_class = serializers.MyPasswordResetSerializer
    throttle_classes = [LoggingThrottle, PasswordResetIPThrottle, PasswordResetEmailThrottle]

class PasswordResetConfirmView(PasswordResetConfirmView):
    serializer_class = serializers.MyPasswordResetConfirmSerializer
    throttle_classes = [LoggingThrottle, PasswordResetConfirmIPThrottle]

class SpaceportAuthView(LoginView):
    serializer_class = serializers.SpaceportAuthSerializer
    throttle_classes = [LoggingThrottle, LoginIPThrottle, LoginIdentifierThrottle]

class MyLoginView(LoginView):
    serializer_class = serializers.MyLoginSerializer
    throttle_classes = [LoggingThrottle, LoginIPThrottle, LoginIdentifierThrottle]

class ToolsViewSet(Base, Create, Destroy):
    permission_classes = [AllowMetadata | IsAuthenticated]

    def create(self, request):
        try:
            tool_url = utils_mediawiki.create_tool_page(request.data, username=request.user.username)
            return Response({'toolUrl': tool_url}, status=drfstatus.HTTP_201_CREATED)
        except Exception as e:
            logger.exception('Create Tool view - {} - {}'.format(e.__class__.__name__, str(e)))
            # TODO: alert via Telegram
            raise exceptions.ValidationError(dict(non_field_errors=str(e)))

    @action(detail=False, methods=['get'], url_path='categories')
    def categories(self, request):
        categories = [
            # copy the ToC from https://wiki.protospace.ca/Tools_we_have
            '1 3D Printer',
            '2 Laser Cutter',
            '3 Wood/Plastic CNC',
            '4 Automotive tool',
            '5 Electronics equipment',
            '6 Metalworking tool',
            '7 Woodworking and plasticworking tool',
            '8 Textile, Leather, Vinyl, and Media tool',
            '9 Measuring and inspection tool',
            '10 Miscellaneous or other',
        ]
        return Response([{'value': item.split(' ', 1)[0], 'text': item.split(' ', 1)[1]} for item in categories])

class OIDCAuthView(views.APIView, AuthorizeView):
    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        r = None
        try:
            r = super().get(request, args, kwargs)

            client_id = request.GET.get('client_id', '')
            client = OIDCClient.objects.get(client_id=client_id)
            client_name = client.name.lower()

            user = request.user

            logger.info('OIDC login request for client %s (%s), user: %s', client_name, client_id, user)

            if user.member.paused_date:
                return Response({'error': 'Must be an active member.'}, status=drfstatus.HTTP_403_FORBIDDEN)

            if client_name == 'opswiki':
                if not user.member.vetted_date:
                    return Response({'error': 'Must be a vetted member.'}, status=drfstatus.HTTP_403_FORBIDDEN)

            try:
                location = r.headers['location']
            except (AttributeError, KeyError):
                location = r.headers['Location']

            if client_name == 'vikunja':
                time.sleep(1)
            elif client_name == 'wiki' and settings.DEBUG:
                location = location.replace('wiki.protospace.ca', 'ps-wiki-dev.dns.t0.vc')
            elif client_name in ['wiki_dev', 'wiki', 'opswiki']:
                pass
            else:
                raise

            return Response({'url': location})
        except Exception:
            upstream_status = getattr(r, 'status_code', None) if r is not None else None
            upstream_content = getattr(r, 'content', None) if r is not None else None
            if isinstance(upstream_content, bytes):
                upstream_content = upstream_content.decode('utf-8', errors='replace')
            if isinstance(upstream_content, str):
                upstream_content = upstream_content[:1000]

            logger.exception(
                'OIDC auth view failed for client_id=%r; upstream_status=%r; upstream_content=%r',
                request.GET.get('client_id', ''),
                upstream_status,
                upstream_content,
            )
            return Response(
                {'error': 'OIDC authorization failed.'},
                status=drfstatus.HTTP_500_INTERNAL_SERVER_ERROR,
            )

@api_view()
@permission_classes([AllowAny])
def null_view(request, *args, **kwargs):
    raise Http404
