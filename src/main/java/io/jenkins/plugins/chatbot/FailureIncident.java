package io.jenkins.plugins.chatbot;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.NavigableMap;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * Tests that started failing in the same build, followed until each of them passes again.
 */
final class FailureIncident {

    enum Outcome {
        PASSED,
        FAILED,
        SKIPPED
    }

    private final NavigableMap<Integer, Set<String>> failures = new TreeMap<>();
    private final Set<String> tests;
    private final Set<String> failing;
    private Integer resolvedIn;

    private FailureIncident(int build, Set<String> failed) {
        tests = new TreeSet<>(failed);
        failing = new HashSet<>(failed);
        failures.put(build, new TreeSet<>(failed));
    }

    /**
     * Groups new failures into incidents. The result depends only on the reports, so a late build is handled by
     * evaluating again.
     *
     * @param watchFrom number of the first watched build
     * @param reports test outcomes by build number, including builds before the watch. Leave out builds without a
     *     report: they prove neither a failure nor a recovery. A test that ran more than once in a build is FAILED if
     *     any run failed.
     */
    static List<FailureIncident> evaluate(int watchFrom, Map<Integer, Map<String, Outcome>> reports) {
        NavigableMap<Integer, Map<String, Outcome>> ordered = new TreeMap<>(reports);
        if (ordered.isEmpty()) {
            return List.of();
        }
        Integer lastBeforeWatch = ordered.lowerKey(watchFrom);
        int baseline = lastBeforeWatch != null ? lastBeforeWatch : ordered.firstKey();
        Set<String> alreadyFailing = testsWith(Outcome.FAILED, ordered.get(baseline));

        List<FailureIncident> incidents = new ArrayList<>();
        ordered.tailMap(baseline, false).forEach((build, report) -> {
            Set<String> passed = testsWith(Outcome.PASSED, report);
            Set<String> failed = testsWith(Outcome.FAILED, report);
            alreadyFailing.removeAll(passed);
            failed.removeAll(alreadyFailing);
            for (FailureIncident incident : incidents) {
                if (incident.resolvedIn == null) {
                    incident.update(build, passed, failed);
                    failed.removeAll(incident.tests);
                }
            }
            if (!failed.isEmpty()) {
                incidents.add(new FailureIncident(build, failed));
            }
        });
        return incidents;
    }

    private void update(int build, Set<String> passed, Set<String> failed) {
        Set<String> failedAgain = new TreeSet<>(tests);
        failedAgain.retainAll(failed);
        if (!failedAgain.isEmpty()) {
            failures.put(build, failedAgain);
        }
        failing.addAll(failedAgain);
        failing.removeAll(passed);
        if (failing.isEmpty()) {
            resolvedIn = build;
        }
    }

    private static Set<String> testsWith(Outcome outcome, Map<String, Outcome> report) {
        Set<String> tests = new HashSet<>();
        report.forEach((test, actual) -> {
            if (actual == outcome) {
                tests.add(test);
            }
        });
        return tests;
    }

    /** Failing tests by build number. The first key is the first affected build, the size is the recurrence count. */
    NavigableMap<Integer, Set<String>> getFailures() {
        return Collections.unmodifiableNavigableMap(failures);
    }

    /** Build in which the last failing test passed, or {@code null} while the incident is open. */
    Integer getResolvedIn() {
        return resolvedIn;
    }
}
