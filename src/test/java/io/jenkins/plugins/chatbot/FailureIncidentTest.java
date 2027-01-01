package io.jenkins.plugins.chatbot;

import static io.jenkins.plugins.chatbot.FailureIncident.Outcome.FAILED;
import static io.jenkins.plugins.chatbot.FailureIncident.Outcome.PASSED;
import static io.jenkins.plugins.chatbot.FailureIncident.Outcome.SKIPPED;
import static org.junit.jupiter.api.Assertions.assertEquals;

import io.jenkins.plugins.chatbot.FailureIncident.Outcome;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import org.junit.jupiter.api.Test;

class FailureIncidentTest {

    private static final int WATCH_FROM = 10;

    private final Map<Integer, Map<String, Outcome>> reports = new TreeMap<>();

    @Test
    void groupsTestsThatStartFailingTogetherUntilAllPass() {
        reports.put(9, Map.of("a", PASSED, "b", PASSED));
        reports.put(10, Map.of("a", FAILED, "b", FAILED));
        reports.put(11, Map.of("a", PASSED, "b", FAILED));
        reports.put(12, Map.of("a", PASSED, "b", PASSED));

        assertIncidents("{10=[a, b], 11=[b]} resolved in 12");
    }

    @Test
    void keepsMemberThatFailsAgainInTheOpenIncident() {
        reports.put(9, Map.of("a", PASSED, "b", PASSED));
        reports.put(10, Map.of("a", FAILED, "b", FAILED));
        reports.put(11, Map.of("a", PASSED, "b", FAILED));
        reports.put(12, Map.of("a", FAILED, "b", PASSED));

        assertIncidents("{10=[a, b], 11=[b], 12=[a]} resolved in null");
    }

    @Test
    void opensSeparateIncidentForLaterFailureAndForFailureAfterRecovery() {
        reports.put(9, Map.of("a", PASSED, "b", PASSED));
        reports.put(10, Map.of("a", FAILED, "b", PASSED));
        reports.put(11, Map.of("a", FAILED, "b", FAILED));
        reports.put(12, Map.of("a", PASSED, "b", FAILED));
        reports.put(13, Map.of("a", FAILED, "b", FAILED));

        assertIncidents(
                "{10=[a], 11=[a]} resolved in 12",
                "{11=[b], 12=[b], 13=[b]} resolved in null",
                "{13=[a]} resolved in null");
    }

    @Test
    void treatsSkippedAndAbsentTestsAsUnknown() {
        reports.put(9, Map.of("a", SKIPPED));
        reports.put(10, Map.of("a", FAILED, "b", FAILED));
        reports.put(11, Map.of("a", SKIPPED));
        reports.put(12, Map.of());

        assertIncidents("{10=[a, b]} resolved in null");
    }

    @Test
    void ignoresFailuresFromLastReportBeforeWatchUntilTheyPass() {
        reports.put(7, Map.of("a", PASSED));
        reports.put(8, Map.of("a", FAILED));
        reports.put(10, Map.of("a", FAILED));
        reports.put(11, Map.of("a", PASSED));
        reports.put(12, Map.of("a", FAILED));

        assertIncidents("{12=[a]} resolved in null");
    }

    @Test
    void usesFirstWatchedReportAsBaselineWhenThereIsNoEarlierOne() {
        reports.put(12, Map.of("a", FAILED));
        assertIncidents();

        reports.put(11, Map.of("a", PASSED));
        assertIncidents("{12=[a]} resolved in null");
    }

    @Test
    void lateBuildCorrectsStartAndGrouping() {
        reports.put(9, Map.of("a", PASSED, "b", PASSED));
        reports.put(11, Map.of("a", FAILED, "b", FAILED));
        assertIncidents("{11=[a, b]} resolved in null");

        reports.put(10, Map.of("a", FAILED, "b", PASSED));
        assertIncidents("{10=[a], 11=[a]} resolved in null", "{11=[b]} resolved in null");
    }

    @Test
    void findsNothingWithoutReports() {
        assertIncidents();
    }

    private void assertIncidents(String... expected) {
        assertEquals(
                List.of(expected),
                FailureIncident.evaluate(WATCH_FROM, reports).stream()
                        .map(incident -> incident.getFailures() + " resolved in " + incident.getResolvedIn())
                        .toList());
    }
}
