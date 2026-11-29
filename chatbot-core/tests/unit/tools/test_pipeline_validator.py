"""Unit tests for Jenkinsfile structural checks."""

# pylint: disable=missing-function-docstring,duplicate-code

import pytest

from api.tools.pipeline_validator import PipelineValidationResult, validate_pipeline_syntax


class TestValidatePipelineSyntax:
    """Tests for the full validate_pipeline_syntax entrypoint."""

    def test_empty_pipeline(self):
        res = validate_pipeline_syntax("")
        assert res.is_valid is False
        assert res.pipeline_type == "unknown"
        assert "empty" in res.errors[0].lower()

    def test_whitespace_pipeline(self):
        res = validate_pipeline_syntax("   \n\t  ")
        assert res.is_valid is False
        assert res.pipeline_type == "unknown"

    def test_valid_declarative_pipeline(self):
        pipeline = """
        pipeline {
            agent any
            stages {
                stage('Build') {
                    steps {
                        sh 'mvn clean package'
                    }
                }
                stage('Test') {
                    steps {
                        junit '**/target/*.xml'
                    }
                }
            }
            post {
                always {
                    cleanWs()
                }
                failure {
                    mail to: 'team@example.com', subject: 'Failed'
                }
            }
        }
        """
        res = validate_pipeline_syntax(pipeline)
        assert res.is_valid is True
        assert res.pipeline_type == "declarative"
        assert len(res.errors) == 0
        assert res.stages == ["Build", "Test"]

    def test_missing_agent_directive(self):
        pipeline = """
        pipeline {
            stages {
                stage('Build') {
                    steps {
                        sh 'echo hello'
                    }
                }
            }
        }
        """
        res = validate_pipeline_syntax(pipeline)
        assert res.is_valid is False
        assert any("missing required 'agent'" in e.lower() for e in res.errors)

    def test_missing_stages_block(self):
        pipeline = """
        pipeline {
            agent any
        }
        """
        res = validate_pipeline_syntax(pipeline)
        assert res.is_valid is False
        assert any("missing required 'stages'" in e.lower() for e in res.errors)

    def test_empty_stages_block(self):
        pipeline = """
        pipeline {
            agent any
            stages {
            }
        }
        """
        res = validate_pipeline_syntax(pipeline)
        assert res.is_valid is False
        assert any("must contain at least one stage" in e.lower() for e in res.errors)

    def test_direct_steps_in_stage_without_steps_block(self):
        pipeline = """
        pipeline {
            agent any
            stages {
                stage('Build') {
                    sh 'mvn clean install'
                }
            }
        }
        """
        res = validate_pipeline_syntax(pipeline)
        assert res.is_valid is False
        assert any("steps { ... }" in e for e in res.errors)

    def test_stage_with_parallel(self):
        pipeline = """
        pipeline {
            agent any
            stages {
                stage('Parallel Test') {
                    parallel {
                        stage('Unit') { steps { echo 'unit' } }
                        stage('Integration') { steps { echo 'integ' } }
                    }
                }
            }
        }
        """
        res = validate_pipeline_syntax(pipeline)
        assert res.is_valid is True

    def test_unknown_post_condition(self):
        pipeline = """
        pipeline {
            agent any
            stages {
                stage('Build') {
                    steps { echo 'hi' }
                }
            }
            post {
                on_error {
                    echo 'bad condition'
                }
            }
        }
        """
        res = validate_pipeline_syntax(pipeline)
        assert res.is_valid is True
        assert any("unknown post-condition 'on_error'" in w.lower() for w in res.warnings)

    def test_scripted_pipeline(self):
        scripted = """
        node('linux') {
            stage('Build') {
                sh 'make'
            }
            stage('Deploy') {
                echo 'done'
            }
        }
        """
        res = validate_pipeline_syntax(scripted)
        assert res.is_valid is True
        assert res.pipeline_type == "scripted"
        assert res.stages == ["Build", "Deploy"]
        assert any("declarative" in s.lower() for s in res.suggestions)

    def test_unbalanced_scripted_pipeline(self):
        scripted = "node { stage('Build') { sh 'make' }"
        res = validate_pipeline_syntax(scripted)
        assert res.is_valid is False
        assert res.pipeline_type == "scripted"
        assert len(res.errors) > 0

    def test_unknown_script_type(self):
        res = validate_pipeline_syntax("print('Hello from Python')")
        assert res.is_valid is False
        assert res.pipeline_type == "unknown"
        assert any("not a recognizable jenkins pipeline" in e.lower() for e in res.errors)

    def test_to_dict_method(self):
        res = PipelineValidationResult(
            is_valid=True,
            pipeline_type="declarative",
            errors=[],
            warnings=[],
            suggestions=["Add post"],
            stages=["Build"],
        )
        d = res.to_dict()
        assert d["is_valid"] is True
        assert d["pipeline_type"] == "declarative"
        assert d["stages"] == ["Build"]

    def test_scripted_nested_blocks_ignore_comments_and_strings(self):
        script = r"""#!/usr/bin/env groovy
        // pipeline { stage('Comment') }
        if (params.BUILD) {
            node /* label follows */ ('linux') {
                echo "not a stage('Quoted') or node {"
                echo '''not a pipeline { or stage('Triple quoted')'''
                /* stage('Block comment') { } */
                try {
                    stage(/* label */ 'Build with \'quotes\'') { sh 'make' }
                } finally {
                    stage("Cleanup") { echo "done" }
                }
                stage("${params.STAGE_NAME}") { echo "dynamic" }
                custom.stage('Member call')
            }
        }
        """
        result = validate_pipeline_syntax(script)
        assert result.is_valid
        assert result.pipeline_type == "scripted"
        assert result.stages == ["Build with 'quotes'", "Cleanup"]

    def test_interpolation_and_slashy_literals_are_opaque(self):
        script = r"""
        node {
            def pattern = /stage('Regex') { } \//
            def path = $/node { stage('Dollar slashy') ${"inner }"} /$
            def message = "value ${['[', "nested ${ "stage('Interpolation') }" }"].join(' ')}"
            def quotient = 20 / 5
            stage('Real') { echo message }
        }
        """
        result = validate_pipeline_syntax(script)
        assert result.is_valid
        assert result.stages == ["Real"]

    def test_fake_pipeline_headers_do_not_classify_a_script(self):
        script = r"""
        // pipeline { }
        def sample = "node('linux') { stage('Ghost') {} }"
        def regex = /pipeline \{/
        object.node('linux') { echo sample }
        """
        result = validate_pipeline_syntax(script)
        assert not result.is_valid
        assert result.pipeline_type == "unknown"
        assert not result.stages

    def test_only_immediate_agent_and_stage_sections_count(self):
        result = validate_pipeline_syntax("""
        pipeline {
            stages {
                stage("Build") {
                    agent any
                    when { expression { steps { echo "not steps" } } }
                }
            }
        }
        """)
        assert not result.is_valid
        assert result.stages == ["Build"]
        assert any("Missing required 'agent'" in error for error in result.errors)
        assert any("Stage 'Build' is missing" in error for error in result.errors)

    def test_declarative_nested_stages_in_source_order(self):
        result = validate_pipeline_syntax("""
        pipeline /* declaration */ {
            agent { label 'linux' }
            stages {
                stage('Sequential') {
                    stages {
                        stage(/* names may contain braces */ 'Build }') {
                            steps { echo "stage('Ghost') {" }
                        }
                        stage('Parallel') {
                            parallel {
                                stage('Unit') { steps { echo 'unit' } }
                                stage('Lint') { steps { echo 'lint' } }
                            }
                        }
                    }
                }
                stage('Matrix') {
                    matrix {
                        axes { axis { name 'PLATFORM'; values 'linux', 'windows' } }
                        stages { stage('Test') { steps { echo 'test' } } }
                    }
                }
                stage('Deploy') { steps { echo 'deploy' } }
            }
        }
        """)
        assert result.is_valid
        assert result.stages == [
            "Sequential", "Build }", "Parallel", "Unit", "Lint", "Matrix", "Test", "Deploy",
        ]

    def test_post_checks_only_conditions_in_pipeline_and_stage(self):
        result = validate_pipeline_syntax("""
        pipeline {
            agent none
            stages {
                stage('Build') {
                    steps { script { post { ignored {} } } }
                    post { typo { script { retry(2) { echo 'nested' } } } }
                }
            }
            post /* optional */ {
                always { script { if (params.BUILD) { echo 'ok' } } }
                // bogus {}
            }
        }
        """)
        assert result.is_valid
        assert len(result.warnings) == 1
        assert "Unknown post-condition 'typo'" in result.warnings[0]

    @pytest.mark.parametrize(("script", "message"), [
        ("node {\r\n  echo 'unfinished\r\n}", "Unterminated string at line 2, col 8"),
        ("node {\n  /* unfinished\n}", "Unterminated block comment at line 2, col 3"),
        ("node {\n  echo (\"]\"]\n}", "Unexpected ']' at line 2, col 12"),
        ("node {\n  echo 'done'", "Unclosed '{' at line 1, col 6"),
        ('node { echo "unfinished ${1 + 2', "Unclosed '${' at line 1, col 25"),
    ])
    def test_structural_errors_keep_source_positions(self, script, message):
        result = validate_pipeline_syntax(script)
        assert result.pipeline_type == "scripted"
        assert not result.is_valid
        assert result.errors == [message + "."]
