"""Unit tests for the pipeline validation endpoint."""

# pylint: disable=wrong-import-position,duplicate-code

import sys
from unittest.mock import MagicMock

for mod in (
    "sentence_transformers",
    "litellm",
    "faiss",
    "langchain",
    "langchain.memory",
    "langchain.prompts",
    "langchain.chains",
    "langchain.schema",
    "langchain_community",
    "langchain_community.embeddings",
    "langchain_community.vectorstores",
    "langchain_core",
    "langchain_core.messages",
    "torch",
    "transformers",
    "tokenizers",
):
    if mod not in sys.modules:
        sys.modules[mod] = MagicMock()

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api.models.schemas import MAX_PIPELINE_CONTENT_LENGTH
from api.routes.chatbot import router


@pytest.fixture(name="simple_client")
def simple_client_fixture():
    """Fixture providing a lightweight TestClient for router tests."""
    app = FastAPI()
    app.include_router(router, prefix="/api/chatbot")
    return TestClient(app)


def test_validate_valid_pipeline_endpoint(simple_client):
    """Test validating a valid declarative pipeline through API."""
    pipeline = """
    pipeline {
        agent any
        stages {
            stage('Build') {
                steps {
                    sh 'mvn clean install'
                }
            }
        }
    }
    """
    response = simple_client.post(
        "/api/chatbot/pipeline/validate",
        json={"pipeline_content": pipeline},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_valid"] is True
    assert data["pipeline_type"] == "declarative"
    assert data["errors"] == []
    assert data["stages"] == ["Build"]


def test_validate_pipeline_missing_top_level_agent(simple_client):
    """Check that a stage-level agent cannot replace the required pipeline agent.

    The request contains a nonempty Jenkinsfile, so the API should return HTTP 200.
    The validation report should set is_valid to false and identify the missing
    top-level agent even though the Build stage declares its own agent.
    """
    pipeline = """
    pipeline {
        stages {
            stage('Build') {
                agent any
                steps {
                    sh 'mvn clean install'
                }
            }
        }
    }
    """
    response = simple_client.post(
        "/api/chatbot/pipeline/validate",
        json={"pipeline_content": pipeline},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_valid"] is False
    assert any("Missing required 'agent' directive" in err for err in data["errors"])


def test_validate_empty_pipeline_endpoint(simple_client):
    """Test submitting empty pipeline content."""
    response = simple_client.post(
        "/api/chatbot/pipeline/validate",
        json={"pipeline_content": "   "},
    )

    assert response.status_code == 422  # Pydantic validation error for empty content


def test_validate_pipeline_at_size_limit(simple_client):
    """Accept a valid Jenkinsfile at the maximum supported length."""
    pipeline = "node { stage('Build') { echo 'ok' } }".ljust(MAX_PIPELINE_CONTENT_LENGTH)

    response = simple_client.post(
        "/api/chatbot/pipeline/validate",
        json={"pipeline_content": pipeline},
    )

    assert response.status_code == 200
    assert response.json()["is_valid"] is True


def test_reject_oversized_pipeline_before_parsing(simple_client, mocker):
    """Reject a Jenkinsfile one character over the limit before tokenizing it."""
    validate = mocker.patch("api.routes.chatbot.validate_pipeline_syntax")
    response = simple_client.post(
        "/api/chatbot/pipeline/validate",
        json={"pipeline_content": "x" * (MAX_PIPELINE_CONTENT_LENGTH + 1)},
    )

    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "pipeline_content"]
    assert error["type"] == "string_too_long"
    assert error["ctx"]["max_length"] == MAX_PIPELINE_CONTENT_LENGTH
    validate.assert_not_called()


def test_scripted_endpoint_shape_and_schema(simple_client):
    """Keep the wire contract while describing its structural scope."""
    response = simple_client.post(
        "/api/chatbot/pipeline/validate",
        json={"pipeline_content": "if (ready) { node { stage('Build') { echo 'ok' } } }"},
    )
    assert response.status_code == 200
    report = response.json()
    assert set(report) == {
        "is_valid", "pipeline_type", "errors", "warnings", "suggestions", "stages",
    }
    assert report["is_valid"] is True
    assert report["pipeline_type"] == "scripted"
    assert report["stages"] == ["Build"]

    schemas = simple_client.get("/openapi.json").json()["components"]["schemas"]
    description = schemas["PipelineValidateResponse"]["properties"]["is_valid"]["description"]
    assert "structural checks" in description
    request_schema = schemas["PipelineValidateRequest"]["properties"]["pipeline_content"]
    assert request_schema["maxLength"] == MAX_PIPELINE_CONTENT_LENGTH


@pytest.mark.parametrize("condition, valid", [("always { echo 'done' }", True), ("always", False)])
def test_validate_declarative_headers_and_nested_stages(simple_client, condition, valid):
    """Return structural errors in the report and only list statically known names."""
    pipeline = """
    @Library('common') _
    import org.example.Build
    pipeline {
        agent any
        stages {
            stage("Build ${params.TARGET}") {
                failFast true
                parallel {
                    stage('Unit') { steps { echo 'unit' } }
                    stage('Lint') { steps { echo 'lint' } }
                }
            }
        }
        post { CONDITION }
    }
    """
    response = simple_client.post(
        "/api/chatbot/pipeline/validate",
        json={"pipeline_content": pipeline.replace("CONDITION", condition)},
    )
    assert response.status_code == 200
    report = response.json()
    assert report["is_valid"] is valid
    assert report["pipeline_type"] == "declarative"
    assert report["stages"] == ["Unit", "Lint"]
    if valid:
        assert report["errors"] == []
    else:
        assert any("post-condition 'always'" in error for error in report["errors"])
