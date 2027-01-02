package io.jenkins.plugins.chatbot;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.jenkins.plugins.chatbot.FailureIncident.Outcome;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import net.sf.json.JSONArray;
import net.sf.json.JSONObject;
import org.junit.jupiter.api.Test;

/**
 * Replays labeled build histories in the order the builds finish and compares three notice policies.
 * All policies share the same baseline and unknown handling, so only the grouping differs.
 */
class IncidentPolicyComparisonTest {

    /** Returns the findings for the reports seen so far, each as failing tests by build number. */
    private interface Policy {
        List<Map<Integer, Set<String>>> findings(int watchFrom, Map<Integer, Map<String, Outcome>> reports);
    }

    /** Hand-written edge cases, including ones where grouping by starting build goes wrong. */
    @Test
    void comparesPoliciesOnSyntheticHistories() throws IOException {
        String histories = "synthetic-incident-histories.json";
        assertEquals(
                "recall 15/15, false merges 0, notices per incident 4.00, delay 0.20 builds",
                measure(histories, IncidentPolicyComparisonTest::perFailure));
        assertEquals(
                "recall 15/15, false merges 0, notices per incident 1.67, delay 0.20 builds",
                measure(histories, IncidentPolicyComparisonTest::perTest));
        assertEquals(
                "recall 14/15, false merges 3, notices per incident 1.13, delay 0.21 builds",
                measure(histories, IncidentPolicyComparisonTest::perStartingBuild));
    }

    /** Held-out builds from ci.jenkins.io, collected from GitHub checks after the rule was written. */
    @Test
    void comparesPoliciesOnRealHistories() throws IOException {
        String histories = "real-incident-histories.json";
        assertEquals(
                "recall 9/9, false merges 0, notices per incident 21.44, delay 0.00 builds",
                measure(histories, IncidentPolicyComparisonTest::perFailure));
        assertEquals(
                "recall 9/9, false merges 0, notices per incident 6.56, delay 0.00 builds",
                measure(histories, IncidentPolicyComparisonTest::perTest));
        assertEquals(
                "recall 9/9, false merges 0, notices per incident 1.11, delay 0.00 builds",
                measure(histories, IncidentPolicyComparisonTest::perStartingBuild));
    }

    private static List<Map<Integer, Set<String>>> perStartingBuild(
            int watchFrom, Map<Integer, Map<String, Outcome>> reports) {
        List<Map<Integer, Set<String>>> findings = new ArrayList<>();
        FailureIncident.evaluate(watchFrom, reports).forEach(incident -> findings.add(incident.getFailures()));
        return findings;
    }

    private static List<Map<Integer, Set<String>>> perTest(int watchFrom, Map<Integer, Map<String, Outcome>> reports) {
        Set<String> tests = new TreeSet<>();
        reports.values().forEach(report -> tests.addAll(report.keySet()));
        List<Map<Integer, Set<String>>> findings = new ArrayList<>();
        for (String test : tests) {
            Map<Integer, Map<String, Outcome>> onlyTest = new TreeMap<>();
            reports.forEach((build, report) ->
                    onlyTest.put(build, report.containsKey(test) ? Map.of(test, report.get(test)) : Map.of()));
            findings.addAll(perStartingBuild(watchFrom, onlyTest));
        }
        return findings;
    }

    private static List<Map<Integer, Set<String>>> perFailure(
            int watchFrom, Map<Integer, Map<String, Outcome>> reports) {
        List<Map<Integer, Set<String>>> findings = new ArrayList<>();
        perTest(watchFrom, reports)
                .forEach(finding -> finding.forEach((build, tests) -> findings.add(Map.of(build, tests))));
        return findings;
    }

    private static String measure(String histories, Policy policy) throws IOException {
        int incidents = 0;
        int recalled = 0;
        int falseMerges = 0;
        int notices = 0;
        int delay = 0;

        for (Object item : loadHistories(histories)) {
            JSONObject history = (JSONObject) item;
            int watchFrom = history.getInt("watchFrom");
            Map<Integer, Map<String, Outcome>> reports = parseReports(history.getJSONObject("reports"));
            List<Integer> delivery = new ArrayList<>();
            history.getJSONArray("delivery").forEach(build -> delivery.add((Integer) build));

            Map<Integer, Map<String, Outcome>> seen = new HashMap<>(reports);
            seen.keySet().removeIf(build -> build >= watchFrom);
            List<Map<Integer, Set<String>>> sent = new ArrayList<>();
            List<Integer> sentAt = new ArrayList<>();
            List<Map<Integer, Set<String>>> findings = List.of();
            for (int position = 0; position < delivery.size(); position++) {
                int build = delivery.get(position);
                if (reports.containsKey(build)) {
                    seen.put(build, reports.get(build));
                }
                findings = policy.findings(watchFrom, seen);
                for (Map<Integer, Set<String>> finding : findings) {
                    // A finding that shares a failure with an earlier notice is an update, not a new notice.
                    if (sent.stream().noneMatch(notice -> overlaps(notice, finding))) {
                        sent.add(finding);
                        sentAt.add(position);
                    }
                }
            }
            notices += sent.size();

            List<Map<Integer, Set<String>>> labels = new ArrayList<>();
            for (Object labelItem : history.getJSONArray("incidents")) {
                JSONObject incident = (JSONObject) labelItem;
                Map<Integer, Set<String>> label = parseFailures(incident.getJSONObject("failures"), reports);
                labels.add(label);
                incidents++;

                int introduced = incident.getInt("introduced");
                int firstAffected = 0;
                while (delivery.get(firstAffected) < introduced) {
                    firstAffected++;
                }
                for (int i = 0; i < sent.size(); i++) {
                    if (overlaps(sent.get(i), label)) {
                        recalled++;
                        delay += sentAt.get(i) - firstAffected;
                        break;
                    }
                }
            }
            for (Map<Integer, Set<String>> finding : findings) {
                if (labels.stream().filter(label -> overlaps(finding, label)).count() > 1) {
                    falseMerges++;
                }
            }
        }
        return String.format(
                Locale.ROOT,
                "recall %d/%d, false merges %d, notices per incident %.2f, delay %.2f builds",
                recalled,
                incidents,
                falseMerges,
                (double) notices / incidents,
                (double) delay / recalled);
    }

    private static boolean overlaps(Map<Integer, Set<String>> first, Map<Integer, Set<String>> second) {
        return first.entrySet().stream()
                .anyMatch(entry ->
                        !Collections.disjoint(entry.getValue(), second.getOrDefault(entry.getKey(), Set.of())));
    }

    private static JSONArray loadHistories(String name) throws IOException {
        try (InputStream input = IncidentPolicyComparisonTest.class.getResourceAsStream(name)) {
            return JSONArray.fromObject(new String(input.readAllBytes(), StandardCharsets.UTF_8));
        }
    }

    /** In the fixtures, "*" means every test of the history in a report, and every failed test of the build in a label. */
    private static Map<Integer, Map<String, Outcome>> parseReports(JSONObject json) {
        Set<String> allTests = new TreeSet<>();
        for (Object byOutcome : json.values()) {
            for (Object tests : ((JSONObject) byOutcome).values()) {
                ((JSONArray) tests).forEach(test -> allTests.add((String) test));
            }
        }
        allTests.remove("*");
        Map<Integer, Map<String, Outcome>> reports = new HashMap<>();
        for (Object build : json.keySet()) {
            JSONObject byOutcome = json.getJSONObject((String) build);
            Map<String, Outcome> report = new HashMap<>();
            for (Object outcome : byOutcome.keySet()) {
                JSONArray tests = byOutcome.getJSONArray((String) outcome);
                for (Object test : tests.contains("*") ? allTests : tests) {
                    report.put((String) test, Outcome.valueOf(((String) outcome).toUpperCase(Locale.ROOT)));
                }
            }
            reports.put(Integer.valueOf((String) build), report);
        }
        return reports;
    }

    private static Map<Integer, Set<String>> parseFailures(
            JSONObject json, Map<Integer, Map<String, Outcome>> reports) {
        Map<Integer, Set<String>> failures = new HashMap<>();
        for (Object key : json.keySet()) {
            int build = Integer.parseInt((String) key);
            Set<String> tests = new TreeSet<>();
            JSONArray labeled = json.getJSONArray((String) key);
            reports.get(build).forEach((test, outcome) -> {
                if (outcome == Outcome.FAILED && (labeled.contains("*") || labeled.contains(test))) {
                    tests.add(test);
                }
            });
            assertTrue(labeled.contains("*") || tests.size() == labeled.size(), "Label does not match build " + build);
            failures.put(build, tests);
        }
        return failures;
    }
}
