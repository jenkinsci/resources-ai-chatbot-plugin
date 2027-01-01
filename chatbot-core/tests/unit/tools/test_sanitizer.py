"""Focused tests for Jenkins log sanitization."""

import time
from types import SimpleNamespace

import pytest

from api.prompts.prompt_builder import build_prompt
from api.tools.sanitizer import sanitize_logs


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        (None, ""),
        ("TOKEN=abc123", "TOKEN=[REDACTED]"),
        ("export TOKEN=abc123", "export TOKEN=[REDACTED]"),
        ("+ TOKEN=abc123", "+ TOKEN=[REDACTED]"),
        ("257: TOKEN=abc123", "257: TOKEN=[REDACTED]"),
        ("clientSecret=abc123", "clientSecret=[REDACTED]"),
        ("accessToken=abc123", "accessToken=[REDACTED]"),
        ("AWS_SECRET_ACCESS_KEY=fake-secret", "AWS_SECRET_ACCESS_KEY=[REDACTED]"),
        ("PASSWORD=my secret password", "PASSWORD=[REDACTED]"),
        ('TOKEN="abc123"', 'TOKEN="[REDACTED]"'),
        ("PASSWORD='abc123'", "PASSWORD='[REDACTED]'"),
        (
            '"api_key": "abc", "status": "failed"',
            '"api_key": "[REDACTED]", "status": "failed"',
        ),
        (
            '"api_key": "abc", "client_secret": "def", "status": "failed"',
            '"api_key": "[REDACTED]", "client_secret": "[REDACTED]", '
            '"status": "failed"',
        ),
    ],
)
def test_redacts_secret_assignments(raw, expected):
    """Redact assignment-shaped secrets while preserving surrounding syntax."""
    assert sanitize_logs(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ERROR: password=hunter2", "ERROR: password=[REDACTED]"),
        ("ERROR: password:hunter2", "ERROR: password:[REDACTED]"),
        ("mysql:\n  password: hunter2", "mysql:\n  password: [REDACTED]"),
        (
            '{"db": {"password": "hunter2"}}',
            '{"db": {"password": "[REDACTED]"}}',
        ),
        (
            "User Question:\nDB_PASSWORD=hunter2",
            "User Question:\nDB_PASSWORD=[REDACTED]",
        ),
        (
            'mysql:\n  credentials:\n    password: "abc,123"',
            'mysql:\n  credentials:\n    password: "[REDACTED]"',
        ),
        (
            'ERROR: secret: docker login -p "abc,123"',
            "ERROR: secret: [REDACTED]",
        ),
        ("password: docker login my secret -p abc", "password: [REDACTED]"),
        (
            "ERROR: docker login -u bob -p abc123 ghcr.io",
            "ERROR: docker login -u bob -p [REDACTED] ghcr.io",
        ),
        ("secret: docker login hunter2", "secret: [REDACTED]"),
        ("ERROR: password:\n  hunter2", "ERROR: password:\n  [REDACTED]"),
    ],
)
def test_redacts_secret_assignments_after_another_label(raw, expected):
    """Redact a secret when a non-secret label comes right before it."""
    assert sanitize_logs(raw) == expected


def test_keeps_labels_below_a_secret_name():
    """Redact only the secret in a JCasC block, not the labels below credentials."""
    raw = "\n".join(
        [
            "jenkins:",
            "  credentials:",
            "    system:",
            "      domainCredentials:",
            "      - credentials:",
            "        - usernamePassword:",
            '            id: "github"',
            '            password: "hunter2"',
        ]
    )
    assert sanitize_logs(raw) == raw.replace("hunter2", "[REDACTED]")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("credentials:\n  admin: hunter2", "credentials:\n  [REDACTED]"),
        ("password:\n  hunter2: value", "password:\n  [REDACTED]"),
        ("password:\n  some-secret-value: value", "password:\n  [REDACTED]"),
        ("credentials:\n  system: hunter2", "credentials:\n  [REDACTED]"),
        ("password:\n  User: hunter2", "password:\n  [REDACTED]"),
        (
            "password:\n  db_token:\n    admin: hunter2",
            "password:\n  [REDACTED]\n    [REDACTED]",
        ),
        ('credentials:\n  "admin": "hunter2"', 'credentials:\n  "[REDACTED]"'),
        (
            "a:\n  credentials:\n    'api_key': 'hunter2'",
            "a:\n  credentials:\n    '[REDACTED]'",
        ),
        ("password:\n  db_token: ${x, hunter2}", "password:\n  [REDACTED]"),
        ("password: x secret=hunter2:", "password: [REDACTED]"),
    ],
)
def test_redacts_unknown_label_below_a_secret_name(raw, expected):
    """Redact the line below a secret name unless it starts with a known label."""
    assert sanitize_logs(raw) == expected


def test_redacts_secret_in_prompt_and_keeps_prompt_labels():
    """Redact a secret in the user message without changing the prompt around it."""
    prompt = build_prompt("DB_PASSWORD=hunter2", "", None)
    assert sanitize_logs(prompt) == prompt.replace("hunter2", "[REDACTED]")

    prompt = build_prompt("What is wrong with my password:", "", None)
    assert sanitize_logs(prompt) == prompt


def test_keeps_prompt_sections_after_a_secret_name():
    """Leave each prompt section label unchanged when the text above ends with a secret name."""
    memory = SimpleNamespace(
        chat_memory=SimpleNamespace(
            messages=[SimpleNamespace(type="human", content="Invalid password:")]
        )
    )
    prompt = build_prompt("Reset my password:", "Set the token:", memory, "Enter password:")
    assert sanitize_logs(prompt) == prompt


def test_keeps_chat_history_labels_after_a_secret_name():
    """Leave the next chat turn unchanged when a turn ends with a secret name."""
    raw = "User: I get Invalid password:\nJenkins Assistant: Check the ID, then retry."
    assert sanitize_logs(raw) == raw


@pytest.mark.parametrize("label", ["a: ", "token:\t"])
def test_assignment_redaction_stays_fast_on_long_lines(label):
    """Keep assignment redaction linear on long lines of repeated labels."""
    start = time.perf_counter()
    sanitize_logs(label * 60000)
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "+ kubectl get pods --token=abc123secret",
            "+ kubectl get pods --token=[REDACTED]",
        ),
        (
            "+ mysql --user=root --password=hunter2 mydb",
            "+ mysql --user=root --password=[REDACTED] mydb",
        ),
        (
            "+ mvn deploy -Dpassword=hunter2",
            "+ mvn deploy -Dpassword=[REDACTED]",
        ),
        (
            "+ sonar-scanner -Dsonar.token=abc123 -Dsonar.host.url=http://sq",
            "+ sonar-scanner -Dsonar.token=[REDACTED] -Dsonar.host.url=http://sq",
        ),
        (
            '+ tool --client-secret="abc 123" --verbose',
            '+ tool --client-secret="[REDACTED]" --verbose',
        ),
    ],
)
def test_redacts_secret_cli_options(raw, expected):
    """Redact only the value of a secret --option=value or -Doption=value."""
    assert sanitize_logs(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "docker login -u user --password-stdin registry.example.com",
        "+ tool --token-file=/tmp/token.txt run",
        "+ tool --token --verbose",
        "+ mvn --batch-mode -Dmaven.test.skip=true verify",
        "Pass the --token option or set TOKEN in the job settings.",
    ],
)
def test_keeps_cli_options_without_secret_values(raw):
    """Leave name-only flags, non-secret options and plain text unchanged."""
    assert sanitize_logs(raw) == raw


def test_redacts_authentication_headers():
    """Redact values from common authentication headers."""
    assert sanitize_logs("Authorization: Bearer secret-token") == (
        "Authorization: [REDACTED]"
    )
    assert sanitize_logs("X-API-Key: secret-token") == "X-API-Key: [REDACTED]"
    assert sanitize_logs("Cookie: session=fake-cookie") == "Cookie: [REDACTED]"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            'docker login -u user -p "actual-secret" registry.com',
            'docker login -u user -p "[REDACTED]" registry.com',
        ),
        (
            "docker login -u user --password 'actual-secret' registry.com",
            "docker login -u user --password '[REDACTED]' registry.com",
        ),
        (
            "docker login registry.com --password=actual-secret",
            "docker login registry.com --password=[REDACTED]",
        ),
    ],
)
def test_redacts_docker_login_passwords(raw, expected):
    """Redact Docker login passwords while preserving command structure."""
    assert sanitize_logs(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "+ curl -u admin:11a2b3c4d5e6 https://jenkins.example.com/job/x/build",
            "+ curl -u admin:[REDACTED] https://jenkins.example.com/job/x/build",
        ),
        (
            "+ curl --user=admin:hunter2 https://repo.example.com",
            "+ curl --user=admin:[REDACTED] https://repo.example.com",
        ),
        (
            "+ curl -uadmin:hunter2 https://repo.example.com",
            "+ curl -uadmin:[REDACTED] https://repo.example.com",
        ),
        (
            "+ wget --user=admin:hunter2 https://repo.example.com/a.tgz",
            "+ wget --user=admin:[REDACTED] https://repo.example.com/a.tgz",
        ),
        (
            "+ http --auth admin:hunter2 POST https://x.example.com",
            "+ http --auth admin:[REDACTED] POST https://x.example.com",
        ),
        (
            "+ curl -u a:first -u b:second https://x.example.com",
            "+ curl -u a:[REDACTED] -u b:[REDACTED] https://x.example.com",
        ),
        (
            "+ curl --proxy-user proxy:hunter2 https://x.example.com",
            "+ curl --proxy-user proxy:[REDACTED] https://x.example.com",
        ),
        (
            "+ curl 'https://j.example.com/job/x/buildWithParameters?a=1&b=2' -u admin:hunter2",
            "+ curl 'https://j.example.com/job/x/buildWithParameters?a=1&b=2' -u admin:[REDACTED]",
        ),
        (
            "+ curl -H 'Content-Type: text/plain; charset=utf-8' -u admin:hunter2 https://x",
            "+ curl -H 'Content-Type: text/plain; charset=utf-8' -u admin:[REDACTED] https://x",
        ),
        (
            "+ curl -s -X POST -u 'John Doe:it\"s secret' https://x.example.com",
            "+ curl -s -X POST -u 'John Doe:[REDACTED]' https://x.example.com",
        ),
        (
            "curl -s \\\n  -u admin:hunter2 https://x.example.com",
            "curl -s \\\n  -u admin:[REDACTED] https://x.example.com",
        ),
        (
            "Use `curl -u user:api_token` to authenticate.",
            "Use `curl -u user:[REDACTED]` to authenticate.",
        ),
        (
            "+ curl -fsSLu admin:hunter2 https://repo.example.com",
            "+ curl -fsSLu admin:[REDACTED] https://repo.example.com",
        ),
        (
            "+ curl -fsSLuadmin:hunter2 https://repo.example.com",
            "+ curl -fsSLuadmin:[REDACTED] https://repo.example.com",
        ),
        (
            "+ curl -u root:hunter2 https://repo.example.com",
            "+ curl -u root:[REDACTED] https://repo.example.com",
        ),
        (
            "+ curl -u root:root https://repo.example.com",
            "+ curl -u root:[REDACTED] https://repo.example.com",
        ),
        (
            "+ curl --user root:root https://repo.example.com",
            "+ curl --user root:[REDACTED] https://repo.example.com",
        ),
        (
            "+ curl --proxy-user root:root https://repo.example.com",
            "+ curl --proxy-user root:[REDACTED] https://repo.example.com",
        ),
        (
            "+ http --auth root:root https://x.example.com",
            "+ http --auth root:[REDACTED] https://x.example.com",
        ),
        (
            "+ sudo curl -u root:root https://x.example.com",
            "+ sudo curl -u root:[REDACTED] https://x.example.com",
        ),
        (
            "+ docker run img curl -u root:root https://x.example.com",
            "+ docker run img curl -u root:[REDACTED] https://x.example.com",
        ),
        (
            "+ docker ps; curl -u root:root https://x.example.com",
            "+ docker ps; curl -u root:[REDACTED] https://x.example.com",
        ),
        (
            "+ docker ps\ncurl -u root:root https://x.example.com",
            "+ docker ps\ncurl -u root:[REDACTED] https://x.example.com",
        ),
        (
            "+ curl https://docker.example.com -u root:root",
            "+ curl https://docker.example.com -u root:[REDACTED]",
        ),
        (
            'curl "https://ci.example.com/job?a=1&tool=docker" -u root:root',
            'curl "https://ci.example.com/job?a=1&tool=docker" -u root:[REDACTED]',
        ),
        (
            'curl -H "X: a|b docker " -u root:root https://x.example.com',
            'curl -H "X: a|b docker " -u root:[REDACTED] https://x.example.com',
        ),
        (
            'curl -H "use sudo" -u root:root https://x.example.com',
            'curl -H "use sudo" -u root:[REDACTED] https://x.example.com',
        ),
        (
            '+ sudo $CURL -u root:root https://x.example.com',
            '+ sudo $CURL -u root:[REDACTED] https://x.example.com',
        ),
        (
            '+ sudo ./upload.sh -u root:root',
            '+ sudo ./upload.sh -u root:[REDACTED]',
        ),
        (
            '+ sudo -E curl -u root:root https://x.example.com',
            '+ sudo -E curl -u root:[REDACTED] https://x.example.com',
        ),
        (
            '+ docker run --rm curlimages/curl -u root:root https://x.example.com',
            '+ docker run --rm curlimages/curl -u root:[REDACTED] https://x.example.com',
        ),
        (
            '{"script":"docker ps\\\\ncurl -u root:root https://x.example.com"}',
            '{"script":"docker ps\\\\ncurl -u root:[REDACTED] https://x.example.com"}',
        ),
        (
            'curl -u "admin:$(echo hunter2)" https://x.example.com',
            'curl -u "admin:[REDACTED]" https://x.example.com',
        ),
        (
            'curl -u "admin:$(cat /run/secrets/pw)" https://x.example.com',
            'curl -u "admin:[REDACTED]" https://x.example.com',
        ),
        (
            "+ sudo --auth root:root x",
            "+ sudo --auth root:[REDACTED] x",
        ),
        (
            "+ docker run --proxy-user root:root maven:3",
            "+ docker run --proxy-user root:[REDACTED] maven:3",
        ),
        (
            "+ ./my-sudo -u root:root",
            "+ ./my-sudo -u root:[REDACTED]",
        ),
        (
            "+ curl -u admin:root https://repo.example.com",
            "+ curl -u admin:[REDACTED] https://repo.example.com",
        ),
        (
            "+ curl -sSu 'John Doe:hunter2' https://repo.example.com",
            "+ curl -sSu 'John Doe:[REDACTED]' https://repo.example.com",
        ),
    ],
)
def test_redacts_cli_credential_passwords(raw, expected):
    """Redact only the password of -u (alone or ending a flag group) and --user options."""
    assert sanitize_logs(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "+ curl -u admin https://x.example.com",
        "+ curl -u $USER:$TOKEN https://x.example.com",
        "+ curl -u ${USER}:${TOKEN} https://x.example.com",
        "+ curl --user-agent 'Mozilla/5.0: test' https://x.example.com",
        "+ curl -s https://x.example.com | sort -u",
        "+ curl -s https://x.example.com; grep -u https://y.example.com",
        "Use curl -u with your user name and an API token.",
        "+ docker run -u 1000:1000 -v /src:/src maven:3 mvn -B verify",
        "+ git push -u origin HEAD:main",
        "+ curl -usS https://repo.example.com",
        "+ curl -uL https://repo.example.com",
        "+ curl -fsSL https://repo.example.com/install.sh:latest",
        "+ docker run -iu 1000:1000 maven:3 mvn -B verify",
        "+ git push -fu origin HEAD:main",
        "+ curl -fsSLu $USER:$TOKEN https://repo.example.com",
        "+ docker run -u root:root maven:3 mvn -B verify",
        "args '-u root:root -v /var/run/docker.sock:/var/run/docker.sock'",
        "+ docker run --user jenkins:docker maven:3 mvn -B verify",
        "+ docker run -u 1000:docker maven:3 mvn -B verify",
        "+ sudo -u jenkins:jenkins true",
        "+ podman exec --user root:root app id",
        "+ docker run --rm -v \"$PWD:/src\" -w /src -u root:root maven:3 mvn -B verify",
        "docker.inside('-u root:root') { sh 'make' }",
        "docker.image('maven:3').inside('-v /a:/a -u root:root') { sh 'make' }",
        "+ docker compose run -u root:root app",
        "+ docker create -u root:root maven:3",
        "+ docker run --cap-add SYS_ADMIN -u root:root maven:3",
        "+ docker run \\\n  -u root:root maven:3",
        '+ docker run -u "1000:$(getent group docker)" maven:3',
        "$ docker run -t -d -u 1000:1000 -u root:root maven:3 cat",
        "+ docker run --env=A=1 --network=host -u root:root maven:3",
        '+ docker run -u "$(id -u):$(stat -c %g /var/run/docker.sock)" maven:3',
        "+ docker run --rm \\\n  -u root:root maven:3 mvn -B verify",
        "+ docker run -u root:root curlimages/curl https://x.example.com",
        '+ docker run -u "$(id -u):$(id -g)" maven:3 mvn -B verify',
    ],
)
def test_keeps_cli_options_without_credentials(raw):
    """Leave options without a literal user:password pair unchanged."""
    assert sanitize_logs(raw) == raw


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "//registry.npmjs.org/:_authToken=npm_AbCdEfGhIjKlMnOp0123",
            "//registry.npmjs.org/:_authToken=[REDACTED]",
        ),
        (
            "+ npm config set //registry.npmjs.org/:_authToken npm_AbCdEf0123 --location=project",
            "+ npm config set //registry.npmjs.org/:_authToken [REDACTED] --location=project",
        ),
        (
            "//nexus.example.com/repository/npm/:_password=cGFzc3dvcmQ=",
            "//nexus.example.com/repository/npm/:_password=[REDACTED]",
        ),
        (
            "echo '//registry.npmjs.org/:_authToken=npm_AbCdEf0123' >> ~/.npmrc",
            "echo '//registry.npmjs.org/:_authToken=[REDACTED]' >> ~/.npmrc",
        ),
        ("_auth=dXNlcjpwYXNzd29yZA==", "_auth=[REDACTED]"),
    ],
)
def test_redacts_npm_registry_credentials(raw, expected):
    """Redact npm auth tokens and passwords from .npmrc lines and npm config set."""
    assert sanitize_logs(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        'echo "//registry.npmjs.org/:_authToken=${NPM_TOKEN}" > .npmrc',
        "In .npmrc use :_authToken followed by the token.",
        "The _password field is required.",
        "def f(_password=None): pass",
        "f(_auth=creds, x=1)",
    ],
)
def test_keeps_text_that_only_mentions_npm_credentials(raw):
    """Leave variable references, prose and code that mention npm keys unchanged."""
    assert sanitize_logs(raw) == raw


def test_cli_credential_redaction_stays_fast_on_long_lines():
    """Keep credential option redaction linear on long lines of repeated options."""
    start = time.perf_counter()
    sanitize_logs("curl -u " * 6000)
    for option in ("--env=A=1 ", "-v=/a:/b ", "-e ==a ", "--network=host ", "-u a "):
        sanitize_logs("docker run " + option * 40 + "img -u root:root")
    assert time.perf_counter() - start < 2


def test_redacts_url_credentials():
    """Redact passwords embedded in HTTP and database URLs."""
    assert sanitize_logs("https://user:password@example.com/repository") == (
        "https://user:[REDACTED]@example.com/repository"
    )
    assert sanitize_logs("mongodb://user:password@database.example.com/app") == (
        "mongodb://user:[REDACTED]@database.example.com/app"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://user:pass@host",
            "https://user:[REDACTED]@host",
        ),
        (
            "https://user:p@ss@host/x",
            "https://user:[REDACTED]@host/x",
        ),
        (
            "https://u:a@b@c@host",
            "https://u:[REDACTED]@host",
        ),
        (
            "git clone https://a:p@ss@h1/x then https://b:pw@h2/y",
            "git clone https://a:[REDACTED]@h1/x then https://b:[REDACTED]@h2/y",
        ),
        (
            "https://user:pass@host/x contact me@x.com",
            "https://user:[REDACTED]@host/x contact me@x.com",
        ),
        (
            "https://user:p@ss@host contact me@x.com",
            "https://user:[REDACTED]@host contact me@x.com",
        ),
        (
            "https://user:p@ss@host?mail=a@b.com",
            "https://user:[REDACTED]@host?mail=a@b.com",
        ),
    ],
)
def test_redacts_url_passwords_containing_at_sign(raw, expected):
    """Redact the whole URL password up to the last @ before the host."""
    assert sanitize_logs(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "redis://:hunter2@cache:6379/0",
            "redis://:[REDACTED]@cache:6379/0",
        ),
        (
            "+ export REDIS_URL=redis://:p@ss@cache:6379",
            "+ export REDIS_URL=redis://:[REDACTED]@cache:6379",
        ),
        (
            "https://:ghtoken@github.com/org/repo.git",
            "https://:[REDACTED]@github.com/org/repo.git",
        ),
    ],
)
def test_redacts_url_passwords_without_user_name(raw, expected):
    """Redact a URL password when the user name before it is empty."""
    assert sanitize_logs(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "Listening on http://:8080",
        "Listening on http://:8080/login?from=me@x.com",
    ],
)
def test_keeps_url_with_port_and_no_host(raw):
    """Leave a URL that has only a port unchanged."""
    assert sanitize_logs(raw) == raw


def test_keeps_user_at_host_without_password():
    """Leave user@host text with no URL password unchanged."""
    raw = "+ ssh user@host and mail me@x.com"
    assert sanitize_logs(raw) == raw


def test_redacts_secret_query_parameters():
    """Redact secret query values without removing other parameters."""
    assert sanitize_logs("https://example.com/api?token=secret&debug=true") == (
        "https://example.com/api?token=[REDACTED]&debug=true"
    )
    assert sanitize_logs('curl "https://example.com?api_key=secret"') == (
        'curl "https://example.com?api_key=[REDACTED]"'
    )
    assert sanitize_logs("https://example.com/login?password=secret") == (
        "https://example.com/login?password=[REDACTED]"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("AKIAIOSFODNN7EXAMPLE", "[REDACTED_AWS_KEY]"),
        ("ASIAIOSFODNN7EXAMPLE", "[REDACTED_AWS_KEY]"),
        (
            "ghp_a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6",
            "[REDACTED_GITHUB_TOKEN]",
        ),
        (
            "github_pat_abcdefghijklmnopqrstuvwxyz1234567890",
            "[REDACTED_GITHUB_TOKEN]",
        ),
        ("sk-abcdefghijklmnopqrstuvwxyz123456", "[REDACTED_API_KEY]"),
        ("gsk_abcdefghijklmnopqrstuvwxyz123456", "[REDACTED_API_KEY]"),
        ("sk-proj-abcdefghijklmnopqrstuvwxyz123456", "[REDACTED_API_KEY]"),
        (
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig",
            "[REDACTED_JWT]",
        ),
    ],
)
def test_redacts_known_token_formats(raw, expected):
    """Redact common raw AWS, provider, GitHub, and JWT tokens."""
    assert sanitize_logs(raw) == expected


def test_redacts_complete_private_key_block():
    """Replace a complete private-key block with one marker."""
    raw = "\n".join(
        [
            "before",
            "-----BEGIN RSA PRIVATE KEY-----",
            "key material",
            "-----END RSA PRIVATE KEY-----",
            "after",
        ]
    )

    assert sanitize_logs(raw) == "before\n[REDACTED_PRIVATE_KEY]\nafter"


def test_redacts_truncated_private_key_block():
    """Replace a private-key block even when its closing marker is missing."""
    raw = "before\n-----BEGIN PRIVATE KEY-----\ntruncated key"

    assert sanitize_logs(raw) == "before\n[REDACTED_PRIVATE_KEY]"


def test_redacts_complete_pgp_private_key_block():
    """Replace a complete PGP private-key block with one marker."""
    raw = "\n".join(
        [
            "before",
            "-----BEGIN PGP PRIVATE KEY BLOCK-----",
            "key material",
            "-----END PGP PRIVATE KEY BLOCK-----",
            "after",
        ]
    )

    assert sanitize_logs(raw) == "before\n[REDACTED_PRIVATE_KEY]\nafter"


def test_redacts_truncated_pgp_private_key_block():
    """Replace a PGP private-key block even when its closing marker is missing."""
    raw = "before\n-----BEGIN PGP PRIVATE KEY BLOCK-----\ntruncated key"

    assert sanitize_logs(raw) == "before\n[REDACTED_PRIVATE_KEY]"


def test_preserves_pgp_public_key_block():
    """Leave a PGP public-key block unchanged."""
    raw = "\n".join(
        [
            "before",
            "-----BEGIN PGP PUBLIC KEY BLOCK-----",
            "key material",
            "-----END PGP PUBLIC KEY BLOCK-----",
            "after",
        ]
    )

    assert sanitize_logs(raw) == raw


def test_preserves_normal_non_secret_log_lines():
    """Leave ordinary diagnostic lines unchanged."""
    raw = "\n".join(
        [
            "status=failed",
            "HTTP_STATUS=401",
            "BUILD_NUMBER=123",
            "[ERROR] failed",
            "ERROR: stage: status=failed",
            "User Question:\nwhy did my password fail?",
        ]
    )

    assert sanitize_logs(raw) == raw


def test_is_idempotent():
    """Keep the output unchanged when sanitization is applied twice."""
    raw = "\n".join(
        [
            "TOKEN=abc123",
            "password: abc123",
            "password:abc123",
            "Authorization: Bearer secret-token",
            "https://user:password@example.com/repository",
        ]
    )
    sanitized = sanitize_logs(raw)

    assert sanitize_logs(sanitized) == sanitized


def test_sanitize_logs_combined_multiline_secrets():
    """Ensure multiple secret patterns are redacted in a single payload."""
    raw_log = (
        "BUILD SUCCESS\n"
        "export API_KEY=secret_key_12345\n"
        "docker login -u user -p my_password registry.com\n"
        "Authorization: Bearer secret_token\n"
        "Finished: SUCCESS"
    )
    expected_log = (
        "BUILD SUCCESS\n"
        "export API_KEY=[REDACTED]\n"
        "docker login -u user -p [REDACTED] registry.com\n"
        "Authorization: [REDACTED]\n"
        "Finished: SUCCESS"
    )
    assert sanitize_logs(raw_log) == expected_log
