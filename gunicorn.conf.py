"""Gunicorn Configuration

https://docs.gunicorn.org/en/latest/settings.html
"""

from jolpica_api.logging import LOG_CONFIG

wsgi_app = "jolpica_api.wsgi:application"

bind = "0.0.0.0:5000"

workers = 4

threads = 5

worker_class = "gthread"

# Should be longer than the reverse proxy's idle timeout.
keepalive = 75

# Recycle workers periodically to bound per-process memory growth
# (gthread's timeout does not cover request threads, so this is our only recycle).
max_requests = 20000
max_requests_jitter = 2000

access_log_format = (
    "%({x-forwarded-for}i)s %(u)s %(M)s '%(r)s' %(s)s %(b)s %({origin}i)s '%(a)s'"
    " ||HOST:%({Host}i)s||"
    "||PATH:%(U)s||"
    "||QUERY_STRING:%(q)s||"
    "||METHOD:%(m)s||"
    "||USER_AGENT:%(a)s||"
    "||IP:%({x-forwarded-for}i)s||"
    "||DURATION:%(M)s||"
    "||STATUS:%(s)s||"
    "||REFERER:%({referer}i)s||"
    "||ORIGIN:%({origin}i)s||"
    "||CF_WORKER:%({cf-worker}i)s||"
    # Set by jolpica_api.authentication.middleware; the proxy strips them from responses.
    # Logged as the OTel attributes user.id and user.authentication.method (see jolpica_api/logging.py).
    "||USER_ID:%({x-jolpica-user-id}o)s||"
    "||AUTH_METHOD:%({x-jolpica-auth-method}o)s||"
)

logconfig_dict = LOG_CONFIG
