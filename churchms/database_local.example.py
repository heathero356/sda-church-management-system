# Copy this file to  database_local.py  (same folder) and fill in your MySQL password.
# database_local.py is private and is NOT uploaded to GitHub.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': 'seraphim_church',
        'USER': 'seraphim',
        'PASSWORD': 'PUT-YOUR-PASSWORD-HERE',
        'HOST': '127.0.0.1',
        'PORT': '3306',
        'OPTIONS': {'charset': 'utf8mb4'},
    }
}
