"""Keeps Google's keys locked in the database, so a copy of the file alone can't read anybody's mail.

The key comes from backup.key, which is on this server and in the owner's recovery code. Somebody who has the whole
server has both, so this protects copies, exports and mistakes, not a server that was taken over.
"""
import base64
import hashlib
import hmac

from .backup import BackupError, load_key, lock, unlock

MARK = "locked:"


class Vault:
    def __init__(self, folder):
        self.folder, self._key = folder, None

    @property
    def key(self):
        self._key = self._key or hmac.new(load_key(self.folder), b"google keys", hashlib.sha256).digest()
        return self._key

    def close(self, label, text):
        """The label is locked in with it, so one person's key can't be put in another's place."""
        return MARK + base64.b64encode(lock(self.key, label, text.encode())).decode()

    def open(self, label, text):
        """The words, or "" if it was changed or belongs somewhere else. Older ones were not locked yet."""
        if not text.startswith(MARK):
            return text
        try:
            return unlock(self.key, label, base64.b64decode(text[len(MARK):])).decode()
        except (BackupError, ValueError):
            return ""


def locked(text):
    return text.startswith(MARK)
