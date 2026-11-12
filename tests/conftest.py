import base64
import copy
import json
import sys
from pathlib import Path

import pytest
from nacl.signing import SigningKey

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sq_classroom.default_policy import DEFAULT_POLICY  # noqa: E402


@pytest.fixture
def signing_key():
    return SigningKey.generate()


@pytest.fixture
def public_key_hex(signing_key):
    return signing_key.verify_key.encode().hex()


@pytest.fixture
def make_policy():
    def make(**overrides):
        policy = copy.deepcopy(DEFAULT_POLICY)
        policy["version"] = 1
        policy.update(overrides)
        return policy

    return make


@pytest.fixture
def sign(signing_key):
    def sign(policy, key=None):
        raw = json.dumps(policy).encode()
        signature = (key or signing_key).sign(raw).signature
        return {"payload": base64.b64encode(raw).decode(), "sig": base64.b64encode(signature).decode()}

    return sign
