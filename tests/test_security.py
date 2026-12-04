from classroomgpt.security import encrypt_secret, decrypt_secret, issue_app_token, verify_app_token

def test_encryption_roundtrip():
    assert decrypt_secret(encrypt_secret("sample-refresh-token")) == "sample-refresh-token"

def test_token_roundtrip():
    assert verify_app_token(issue_app_token("account-1")) == "account-1"
