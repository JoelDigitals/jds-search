from django.contrib.auth.hashers import PBKDF2PasswordHasher


class SteadyPBKDF2PasswordHasher(PBKDF2PasswordHasher):
    """The same number of rounds with every version of Django.

    Django raises it with each version and then stores the password anew at the next login. That signs the user out
    everywhere else, again and again if two servers with different versions share one database.
    """

    iterations = 1_000_000
