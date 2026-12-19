import os, sys, tempfile
os.environ.update(
    API_ID="1", API_HASH="x", BOT_TOKEN="1:x", OWNER_ID="999",
    DB_PATH=os.path.join(tempfile.mkdtemp(), "t.db"),
    ADMIN_IDS="555",
)
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
