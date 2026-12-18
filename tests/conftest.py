import os
import tempfile

from cryptography.fernet import Fernet

# Point the app at a throwaway database and key before any app module is imported.
_db_dir = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_db_dir, 'test.db')}"
os.environ["TOKEN_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
