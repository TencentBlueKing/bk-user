"""登录响应测试专用配置，不连接外部服务。"""

SECRET_KEY = "login-response-tests-only"
ALLOWED_HOSTS = ["login.example.com"]
USE_TZ = True
INSTALLED_APPS = (
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "bklogin.bkaccount",
    "bklogin.bkauth",
)
AUTH_USER_MODEL = "bkauth.User"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
LOGIN_URL = "/login/"
BK_COOKIE_NAME = "bk_token"
BK_COOKIE_DOMAIN = ".example.com"
BK_COOKIE_AGE = 86400
BK_INACTIVE_COOKIE_AGE = 7200
BK_USERMGR_API_URL = "http://usermgr.example.com"
BK_LOGIN_API_AUTH_ENABLED = False
REQUESTS_POOL_CONNECTIONS = 20
REQUESTS_POOL_MAXSIZE = 20
LANGUAGE_COOKIE_NAME = "blueking_language"
LANGUAGE_COOKIE_PATH = "/"
LANGUAGE_COOKIE_DOMAIN = BK_COOKIE_DOMAIN
BK_LOGIN_COOKIE_EXPIRE_AT_BROWSER_CLOSE = False
