import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apiserver.api import utils
from apiserver.api.models import Course, Member, Session, Transaction, today_local_tz
from apiserver.api.throttles import LoginIdentifierThrottle


ROLE_PASSWORD = 'RobotOnly-LocalDev-Role!2026-Root'

for username in ('robot.ui.instructor', 'robot.ui.director', 'robot.ui.member'):
    identifier = salted_hmac(
        'apiserver.api.throttles.{}'.format(LoginIdentifierThrottle.scope),
        username.casefold(),
        secret=settings.SECRET_KEY,
    ).hexdigest()
    cache_key = LoginIdentifierThrottle.cache_format % {
        'scope': LoginIdentifierThrottle.scope,
        'ident': identifier,
    }
    cache.delete(cache_key)


def ensure_user(username, email, first_name, role):
    user, _ = User.objects.get_or_create(username=username)
    user.email = email
    user.first_name = first_name
    user.last_name = 'Journey'
    user.is_staff = False
    user.is_superuser = False
    user.set_password(ROLE_PASSWORD)
    user.save()

    today = today_local_tz()
    member, _ = Member.objects.get_or_create(user=user)
    member.first_name = first_name
    member.preferred_name = first_name
    member.last_name = 'Journey'
    member.phone = '403-555-0100'
    member.set_details = True
    member.status = 'Current'
    member.current_start_date = today - timedelta(days=40) if role == 'member' else today
    member.application_date = today - timedelta(days=365)
    member.expire_date = utils.add_months(member.current_start_date, 2) if role == 'member' else today + timedelta(days=365)
    member.orientation_date = today - timedelta(days=60) if role == 'member' else None
    member.vetted_date = None if role == 'member' else today
    member.private_notes = ''
    member.monthly_fees = 55
    member.is_director = role == 'director'
    member.is_instructor = role == 'instructor'
    member.is_vetter = role == 'director'
    member.is_staff = False
    member.is_allowed_entry = True
    member.paused_date = None
    member.save()

    return user, member


instructor, instructor_member = ensure_user(
    'robot.ui.instructor',
    'robot-instructor@example.invalid',
    'Robot Instructor',
    'instructor',
)

director, director_member = ensure_user(
    'robot.ui.director',
    'robot-director@example.invalid',
    'Robot Director',
    'director',
)

payment_user, payment_member = ensure_user(
    'robot.ui.member',
    'robot-member@example.invalid',
    'Robot Member',
    'member',
)
Transaction.objects.filter(user=payment_user).delete()
Transaction.objects.create(
    user=payment_user,
    amount=Decimal('1.00'),
    number_of_membership_months=2,
    account_type='Cash',
    category='Membership',
    info_source='System',
    memo='Robot UI membership fixture credit',
)
Transaction.objects.create(
    user=payment_user,
    amount=Decimal('0.00'),
    protocoin=Decimal('5.00'),
    number_of_membership_months=0,
    account_type='Protocoin',
    category='Exchange',
    info_source='System',
    memo='Robot UI payment fixture credit',
)

course, _ = Course.objects.get_or_create(
    name='Robot UI Journey Course',
    defaults={
        'description': 'Course used by the Robot Framework UI journey tests.',
        'tags': 'Software',
        'is_old': False,
    },
)
if course.description != 'Course used by the Robot Framework UI journey tests.' or course.tags != 'Software' or course.is_old:
    course.description = 'Course used by the Robot Framework UI journey tests.'
    course.tags = 'Software'
    course.is_old = False
    course.save()

utils.gen_search_strings()

session = Session.objects.filter(course=course, instructor=instructor).first()
if session is None:
    session = Session.objects.create(
        course=course,
        instructor=instructor,
        datetime=timezone.now() + timedelta(days=365),
        cost=Decimal('0.00'),
        max_students=10,
    )
elif session.datetime < timezone.now() or session.is_cancelled:
    session.datetime = timezone.now() + timedelta(days=365)
    session.cost = Decimal('0.00')
    session.max_students = 10
    session.is_cancelled = False
    session.save()

print('ROLE_FIXTURE_JSON=' + json.dumps({
    'instructor_member_id': instructor_member.id,
    'director_member_id': director_member.id,
    'payment_member_id': payment_member.id,
    'course_id': course.id,
    'session_id': session.id,
}))
