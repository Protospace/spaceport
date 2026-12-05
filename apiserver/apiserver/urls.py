from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from rest_framework import routers
from rest_framework.permissions import AllowAny
from dj_rest_auth.views import LogoutView

from .api import views
from . import secrets, settings

class AllowAnyRouter(routers.DefaultRouter):
    class APIRootView(routers.DefaultRouter.APIRootView):
        # set API route `/` permission to AllowAny
        permission_classes = [AllowAny]


router = AllowAnyRouter()
router.register(r'door', views.DoorViewSet, basename='door')
router.register(r'quiz', views.QuizViewSet, basename='quiz')
router.register(r'todo', views.TodoViewSet, basename='todo')
router.register(r'lockout', views.LockoutViewSet, basename='lockout')
router.register(r'cards', views.CardViewSet, basename='card')
router.register(r'stats', views.StatsViewSet, basename='stats')
router.register(r'drawing', views.DrawingViewSet, basename='drawing')
router.register(r'search', views.SearchViewSet, basename='search')
router.register(r'members', views.MemberViewSet, basename='members')
router.register(r'courses', views.CourseViewSet, basename='course')
router.register(r'history', views.HistoryViewSet, basename='history')
router.register(r'vetting', views.VettingViewSet, basename='vetting')
router.register(r'pinball', views.PinballViewSet, basename='pinball')
router.register(r'storage', views.StorageSpaceViewSet, basename='storage')
router.register(r'hosting', views.HostingViewSet, basename='hosting')
router.register(r'sessions', views.SessionViewSet, basename='session')
router.register(r'training', views.TrainingViewSet, basename='training')
router.register(r'interest', views.InterestViewSet, basename='interest')
router.register(r'protocoin', views.ProtocoinViewSet, basename='protocoin')
router.register(r'minecraft', views.MinecraftViewSet, basename='minecraft')
router.register(r'tools', views.ToolsViewSet, basename='tools')
router.register(r'transactions', views.TransactionViewSet, basename='transaction')
router.register(r'signuphelper', views.SignupHelperViewSet, basename='signuphelper')
router.register(r'charts/membercount', views.MemberCountViewSet, basename='membercount')
router.register(r'charts/signupcount', views.SignupCountViewSet, basename='signupcount')
router.register(r'charts/spaceactivity', views.SpaceActivityViewSet, basename='spaceactivity')
#router.register(r'me', views.FullMemberView, basename='fullmember')
#router.register(r'registration', views.RegistrationViewSet, basename='register')

urlpatterns = [
    path('', include(router.urls)),
    re_path(r'^rest-auth/login/$', views.MyLoginView.as_view(), name='rest_login'),
    re_path(r'^spaceport-auth/login/$', views.SpaceportAuthView.as_view(), name='spaceport_auth'),
    re_path(r'^rest-auth/logout/$', LogoutView.as_view(), name='rest_logout'),
    re_path(r'^password/reset/$', views.PasswordResetView.as_view(), name='rest_password_reset'),
    re_path(r'^password/reset/confirm/$', views.PasswordResetConfirmView.as_view(), name='password_reset_confirm'),
    re_path(r'^password/reset/confirm/(?P<uidb64>[0-9A-Za-z_\-]+)/(?P<token>[0-9A-Za-z]{1,13}-[0-9A-Za-z]{1,32})/$', views.null_view, name='password_reset_confirm'),
    re_path(r'^password/change/', views.PasswordChangeView.as_view(), name='rest_password_change'),
    re_path(r'^registration/', views.RegistrationView.as_view(), name='rest_name_register'),
    re_path(r'^user/', views.UserView.as_view(), name='user'),
    re_path(r'^ping/', views.PingView.as_view(), name='ping'),
    re_path(r'^paste/', views.PasteView.as_view(), name='paste'),
    re_path(r'^backup/', views.BackupView.as_view(), name='backup'),
    re_path(r'^oidc/', views.OIDCAuthView.as_view(), name='oidc'),
    path('openid/', include('oidc_provider.urls', namespace='oidc_provider')),
]

if secrets.IPN_RANDOM:
    IPN_ROUTE = r'^ipn/{}/'.format(secrets.IPN_RANDOM)
    urlpatterns.append(re_path(IPN_ROUTE, views.IpnView.as_view(), name='ipn'))

if secrets.ADMIN_RANDOM:
    ADMIN_ROUTE = '{}/admin/'.format(secrets.ADMIN_RANDOM)
else:
    ADMIN_ROUTE = 'admin/'
urlpatterns.append(path(ADMIN_ROUTE, admin.site.urls))

if settings.DEBUG:
    urlpatterns += [
        path('api-auth/', include('rest_framework.urls')),
    ] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
