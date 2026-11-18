import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sign_policy", ROOT / "tools" / "sign_policy.py")
sign_policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sign_policy)

from sq_classroom.policy import verify_envelope  # noqa: E402


def test_keygen_then_sign_produces_a_verifiable_envelope(tmp_path, capsys):
    key_path = tmp_path / "signing.key"
    sign_policy.keygen(key_path)
    public_key = capsys.readouterr().out.split("public key: ")[1].strip()
    assert oct(key_path.stat().st_mode)[-3:] == "600"

    envelope = sign_policy.sign(ROOT / "site" / "policy.json", key_path)
    published = json.loads((ROOT / "site" / "policy.json").read_text())
    assert verify_envelope(envelope, public_key) == published
