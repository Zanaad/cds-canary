import os
import tempfile

# before canary.settings is imported: a throwaway database and a short warm-up for the live API tests
os.environ.setdefault("CANARY_DB_PATH", os.path.join(tempfile.mkdtemp(), "canary.db"))
os.environ.setdefault("CANARY_WARMUP_DAYS", "7")
