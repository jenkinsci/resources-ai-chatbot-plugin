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

    def test_slashy_commands_operators_and_escaped_backslash(self):
        result = validate_pipeline_syntax(r"""
        node {
            echo /stage('Command') {/
            def value = 'prefix' + /stage('Operator') }/
            def quotient = value / 2 / 3
            echo /escaped backslash ${'\\'}/
            echo /escaped slash\/ with stage('Escaped') {/
            stage('Real') { echo value }
        }
        """)
        assert result.is_valid, result.errors
        assert result.stages == ["Real"]

    def test_slashy_backslash_escapes_the_closing_slash(self):
        result = validate_pipeline_syntax(r"node { echo /backslash\\/ }")
        assert not result.is_valid
        assert "Unterminated string" in result.errors[0]


class TestPipelineStructure:
    """Check which declarations are recognized at each pipeline level."""

    @pytest.mark.parametrize("invalid_stage", [
        "stage { steps { echo 'unnamed' } }",
        "stage('No body')",
        "stage('') { steps { echo 'empty' } }",
        "stage('   ') { steps { echo 'blank' } }",
        'stage("$name", "extra") { steps {} }',
        'stage("$name")',
        "stage() { steps {} }",
        "stage(42) { steps { echo 'numeric' } }",
        "stage('Name', 'Extra') { steps { echo 'extra' } }",
    ])
    def test_malformed_stage_is_rejected_beside_a_valid_stage(self, invalid_stage):
        result = validate_pipeline_syntax(f"""
        pipeline {{
            agent any
            stages {{
                {invalid_stage}
                stage('Real') {{ steps {{ echo 'ok' }} }}
            }}
        }}
        """)
        assert not result.is_valid
        assert any("stage requires" in error for error in result.errors)
        assert result.stages == ["Real"]

    def test_direct_step_is_rejected_even_with_a_steps_block(self):
        result = validate_pipeline_syntax("""
        pipeline {
            agent any
            stages {
                stage('Build') {
                    steps { echo 'valid' }
                    sh 'make'
                }
            }
        }
        """)
        assert not result.is_valid
        assert any("unexpected section 'sh'" in error for error in result.errors)

    @pytest.mark.parametrize(("agent", "message"), [
        ("agent bogus", "invalid 'agent'"),
        ("agent { }", "invalid 'agent'"),
        ("agent any; agent none", "duplicate 'agent'"),
    ])
    def test_invalid_declarative_agent_directive(self, agent, message):
        result = validate_pipeline_syntax(f"""
        pipeline {{
            {agent}
            stages {{ stage('Build') {{ steps {{ echo 'ok' }} }} }}
        }}
        """)
        assert not result.is_valid
        assert any(message in error for error in result.errors)

    def test_rejects_a_second_declarative_pipeline(self):
        result = validate_pipeline_syntax("""
        pipeline {
            agent any
            stages { stage('Build') { steps { echo 'ok' } } }
        }
        pipeline {}
        """)
        assert not result.is_valid
        assert any("single 'pipeline' block" in error for error in result.errors)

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

    @pytest.mark.parametrize("extra", [
        "stages { stage('Duplicate') { steps { echo 'ok' } } }",
        "sh 'unexpected'",
        "post { success {} } post { failure {} }",
        "agent { label 'other' }",
    ])
    def test_invalid_pipeline_siblings(self, extra):
        script = "pipeline { agent any stages { stage('Build') { steps { echo 'ok' } } } "
        assert not validate_pipeline_syntax(script + extra + " }").is_valid

    def test_matrix_rejects_direct_steps(self):
        result = validate_pipeline_syntax("""
        pipeline { agent none stages { stage('Build') { matrix {
            axes { axis { name 'OS'; values 'linux' } }
            sh 'unexpected'
            stages { stage('Run') { steps { echo 'hello' } } }
        } } } }
        """)
        assert not result.is_valid
        assert any("unexpected section 'sh'" in error for error in result.errors)

    def test_slashy_with_comment_and_unbraced_control_flow(self):
        result = validate_pipeline_syntax("""
        node {
            if (ready) echo /* label */ /stage('Fake') {/
            else echo /stage('Ghost') }/
            def fraction = count / total
            stage('Real') { echo 'ok' }
        }
        """)
        assert result.is_valid
        assert result.stages == ["Real"]


class TestDeclarativeReviewCases:
    """Exercise headers, direct directives and nested stage bodies independently."""

    pipeline = "pipeline { agent any; stages { stage('Build') { steps { echo 'ok' } } } }"

    @pytest.mark.parametrize("header", [
        "@Library('shared@main') _",
        "@Library(['one', 'two@v2']) _;",
        "@Library('shared') import org.example.Builder",
        "import org.example.Builder\nimport static org.example.Tools.*",
        "import org.example.Builder as BuilderAlias; import foo.bar.*;",
        "#!/usr/bin/env groovy\r\n// pipeline {}\r\n@Library('utils') _\r\nimport foo.Bar",
        "import foo.Bar\n@Library(/* version */ 'lib@v1') _",
    ])
    def test_declarative_headers(self, header):
        result = validate_pipeline_syntax(header + "\n" + self.pipeline)
        assert result.is_valid, result.errors
        assert result.stages == ["Build"]

    @pytest.mark.parametrize("prefix", [
        "pipeline {}", "def x = 1; pipeline {}", "@Library() _", "def x = 1; @Library() _",
        "import foo.", "import foo.Bar()", "import foo.Bar as", "import static", "import",
        "import foo.'Bar'",
    ])
    def test_invalid_headers_and_second_pipelines_are_rejected(self, prefix):
        result = validate_pipeline_syntax(prefix + "\n" + self.pipeline)
        assert not result.is_valid
        assert result.errors

    @pytest.mark.parametrize(("before", "after"), [
        ("def version = '1.2'", ""),
        ("int runs = 0", ""),
        ("def (major, minor) = [1, 2]", ""),
        ("def tag() { return 'release' }", ""),
        ("", "def tag() { return 'release' }"),
        ("class Config { String name }", ""),
        ("import groovy.transform.Field\n@Field String name = 'app'", ""),
        ("@Library('shared') _\ndef version = '1.2'", "def tag() { return version }"),
        ("properties([disableConcurrentBuilds()])", ""),
        ("node { echo 'before' }", "echo 'after'"),
    ])
    def test_code_outside_the_pipeline_is_a_warning(self, before, after):
        result = validate_pipeline_syntax(f"{before}\n{self.pipeline}\n{after}")
        assert result.is_valid, result.errors
        assert result.pipeline_type == "declarative"
        assert result.stages == ["Build"]
        assert result.warnings == ["Code outside the 'pipeline' block is not checked."]

    def test_code_outside_does_not_hide_errors_in_the_pipeline(self):
        script = "def version = '1.2'\n" + self.pipeline.replace("agent any; ", "")
        result = validate_pipeline_syntax(script)
        assert not result.is_valid
        assert any("Missing required 'agent'" in error for error in result.errors)

    def test_a_second_pipeline_after_the_first_is_rejected(self):
        result = validate_pipeline_syntax(f"import foo.Bar\n{self.pipeline}\n{self.pipeline}")
        assert not result.is_valid

    @pytest.mark.parametrize("section", [
        "failFast(false); parallel { stage('Child') { steps {} } }",
        "failFast true; parallel { stage('Child') { steps { echo 'ok' } } }",
        "parallel { stage('Child') { steps { echo 'ok' } } } failFast false",
        "matrix { failFast true; axes {} stages { stage('Child') { steps {} } } }",
        "failFast true; matrix { axes {} stages { stage('Child') { steps {} } } }",
    ])
    def test_fail_fast_in_concurrent_sections(self, section):
        result = validate_pipeline_syntax(self.pipeline.replace("steps { echo 'ok' }", section))
        assert result.is_valid, result.errors
        assert result.stages == ["Build", "Child"]

    @pytest.mark.parametrize("directive", [
        "failFast", "failFast()", "failFast(true, false)", "failFast 'true'",
        "failFast 1", "failFast {}", "failFast maybe",
        "failFast true; failFast false", "failFast true; sh 'wrong'",
    ])
    def test_invalid_fail_fast_does_not_swallow_the_next_section(self, directive):
        section = directive + " parallel { stage('Child') { steps {} } }"
        result = validate_pipeline_syntax(self.pipeline.replace("steps { echo 'ok' }", section))
        assert not result.is_valid
        assert result.stages == ["Build", "Child"]

    @pytest.mark.parametrize("target", ["agent any", "steps { echo 'ok' }"])
    def test_fail_fast_rejected_outside_concurrent_sections(self, target):
        script = self.pipeline.replace(target, "failFast true; " + target)
        assert not validate_pipeline_syntax(script).is_valid

    @pytest.mark.parametrize("name", [
        '"${params.STAGE}"', '"Test $platform"', '"""Build ${env.BRANCH}"""',
        '"${choose(1, 2)}"', '/Build $job/', '$/Build ${env.JOB_NAME}/$',
    ])
    def test_computed_stage_keeps_literal_children_in_order(self, name):
        result = validate_pipeline_syntax("""
        pipeline { agent any; stages {
            stage('Before') { steps {} }
            stage(NAME) { stages { stage('Child') { steps {} } } }
            stage('After') { steps {} }
        } }
        """.replace("NAME", name))
        assert result.is_valid, result.errors
        assert result.stages == ["Before", "Child", "After"]

    def test_computed_name_still_checks_body(self):
        script = 'pipeline { agent any; stages { stage("$name") { sh "bad" } } }'
        result = validate_pipeline_syntax(script)
        assert not result.is_valid
        assert any("unexpected section" in error for error in result.errors)

    @pytest.mark.parametrize("entry", [
        "always", "typo", "failure()", "success; failure {}", "cleanup;", "/* empty */",
        "failure /* missing body */ success {}", "always {} ; unknown", ";;",
    ])
    def test_bodiless_post_entries(self, entry):
        result = validate_pipeline_syntax(self.pipeline[:-1] + "post { " + entry + " } }")
        assert not result.is_valid
        assert any("post" in error and "body" in error for error in result.errors)

    @pytest.mark.parametrize("section", [
        "steps {} post { always {} ; typo }",
        "matrix { stages { stage('Cell') { steps {} } } post { success } }",
    ])
    def test_bodiless_nested_post_entries(self, section):
        result = validate_pipeline_syntax(self.pipeline.replace("steps { echo 'ok' }", section))
        assert not result.is_valid
        assert any("post" in error and "body" in error for error in result.errors)

    @pytest.mark.parametrize("conditions, duplicate", [
        ("always {} always {}", "always"),
        ("failure { echo 'first' }; success {} failure() { echo 'again' }", "failure"),
        ("custom {} /* repeated */ custom {}", "custom"),
    ])
    def test_duplicate_post_conditions(self, conditions, duplicate):
        script = self.pipeline[:-1] + "post { " + conditions + " } }"
        result = validate_pipeline_syntax(script)
        assert not result.is_valid
        assert result.errors == [f"Duplicate post-condition '{duplicate}'."]

    @pytest.mark.parametrize("section", [
        "steps {} post { success {} success {} }",
        "matrix { stages { stage('Cell') { steps {} } } post { success {} success {} } }",
    ])
    def test_duplicate_nested_post_conditions(self, section):
        result = validate_pipeline_syntax(self.pipeline.replace("steps { echo 'ok' }", section))
        assert not result.is_valid
        assert result.errors == ["Duplicate post-condition 'success'."]

    def test_same_condition_in_separate_post_blocks(self):
        script = """
            pipeline {
                agent any
                stages {
                    stage('Build') {
                        steps { echo 'build' }
                        post { always { echo 'stage' } }
                    }
                }
                post { always { echo 'pipeline' } }
            }
        """
        result = validate_pipeline_syntax(script)
        assert result.is_valid, result.errors
        assert not result.warnings

    def test_post_reports_each_missing_body_without_scanning_nested_steps(self):
        script = self.pipeline[:-1] + """
            post {
                success;
                failure() { script { echo 'always'; retry(2) { sh 'test' } } }
                typo
                custom { echo 'ok' }
            }
        }
        """
        result = validate_pipeline_syntax(script)
        assert not result.is_valid
        assert len(result.errors) == 2
        assert "'success'" in result.errors[0]
        assert "'typo'" in result.errors[1]
        assert len(result.warnings) == 1
        assert "'custom'" in result.warnings[0]
