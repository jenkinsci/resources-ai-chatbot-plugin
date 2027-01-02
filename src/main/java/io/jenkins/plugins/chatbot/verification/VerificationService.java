package io.jenkins.plugins.chatbot.verification;

import hudson.model.Action;
import hudson.model.Actionable;
import hudson.model.Cause;
import hudson.model.CauseAction;
import hudson.model.InvisibleAction;
import hudson.model.Item;
import hudson.model.Job;
import hudson.model.Queue;
import hudson.model.Result;
import hudson.model.Run;
import hudson.model.queue.ScheduleResult;
import hudson.security.ACL;
import hudson.util.HttpResponses;
import java.io.IOException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.logging.Level;
import java.util.logging.Logger;
import java.util.stream.Stream;
import jenkins.model.Jenkins;
import jenkins.model.ParameterizedJobMixIn.ParameterizedJob;
import org.apache.commons.codec.digest.DigestUtils;

final class VerificationService {
    private static final Logger LOGGER = Logger.getLogger(VerificationService.class.getName());
    private static final Duration APPROVAL_WINDOW = Duration.ofMinutes(2);
    private static final Duration OBSERVATION_WINDOW = Duration.ofHours(1);
    private static final int CAPACITY = 1000;
    static final int PER_ACTOR_CAPACITY = 25;
    private static final int RECENT_BUILD_LIMIT = 50;

    enum Command {
        APPROVE,
        DECLINE,
        STATUS,
        STOP
    }

    private enum State {
        PENDING,
        DECLINED,
        EXPIRED,
        REJECTED,
        UNCERTAIN,
        QUEUED,
        RUNNING,
        COMPLETED,
        CANCELLED,
        TIMED_OUT,
        STOPPED
    }

    interface Scheduler {
        ScheduleResult schedule(ParameterizedJob<?, ?> job, Action... actions);

        default void withQueueLock(Runnable submit) {
            Queue.withLock(submit);
        }
    }

    private final Clock clock;
    private final Scheduler scheduler;
    private final Map<String, Proposal> proposals = new HashMap<>();

    VerificationService(Clock clock, Scheduler scheduler) {
        this.clock = clock;
        this.scheduler = scheduler;
    }

    private static String actor() {
        var authentication = Jenkins.getAuthentication2();
        if (ACL.isAnonymous2(authentication)) {
            throw HttpResponses.errorWithoutStack(403, "Sign in to verify a build.");
        }
        return authentication.getName();
    }

    private static boolean eligible(Job<?, ?> job) {
        return VerificationConfiguration.get().allows(job.getFullName())
                && job.hasPermission(Item.BUILD)
                && job instanceof ParameterizedJob<?, ?> task
                && !task.isParameterized()
                && task.isBuildable();
    }

    Map<String, Object> propose(Run<?, ?> source) throws IOException {
        String user = actor();
        Job<?, ?> job = source.getParent();
        job.checkPermission(Item.READ);
        if (!eligible(job)) {
            throw HttpResponses.errorWithoutStack(403, "Verification is not available for this job.");
        }
        Proposal proposal = new Proposal(source, user, clock.instant());
        synchronized (proposals) {
            Instant now = clock.instant();
            proposals.values().removeIf(p -> !now.isBefore(p.retainUntil));
            long actorCount = proposals.values().stream()
                    .filter(p -> p.actor.equals(user))
                    .count();
            if (proposals.size() >= CAPACITY || actorCount >= PER_ACTOR_CAPACITY) {
                throw HttpResponses.errorWithoutStack(429, "Too many verification requests.");
            }
            proposals.put(proposal.id, proposal);
        }
        return proposal.snapshot();
    }

    Map<String, Object> update(Run<?, ?> source, String id, Command command) throws IOException {
        String user = actor();
        Proposal proposal;
        synchronized (proposals) {
            proposal = proposals.get(id);
        }
        if (proposal == null
                || !proposal.actor.equals(user)
                || proposal.job != source.getParent()
                || proposal.sourceNumber != source.getNumber()
                || !clock.instant().isBefore(proposal.retainUntil)) {
            throw HttpResponses.errorWithoutStack(404, "Unknown verification.");
        }
        // Serialize decisions for this proposal only. A duplicate request reads the existing outcome.
        synchronized (proposal) {
            if (!proposal.job.hasPermission(Item.READ)) {
                if (proposal.state == State.PENDING) {
                    proposal.transition(State.REJECTED);
                }
                throw HttpResponses.errorWithoutStack(403, "Build is no longer accessible.");
            }
            Instant now = clock.instant();
            if (proposal.state == State.PENDING) {
                if (!now.isBefore(proposal.expires)) {
                    proposal.transition(State.EXPIRED);
                } else if (command == Command.DECLINE || command == Command.STOP) {
                    proposal.transition(State.DECLINED);
                } else if (command == Command.APPROVE) {
                    proposal.approve(scheduler, clock);
                }
            }
            if (proposal.state == State.UNCERTAIN
                    || proposal.state == State.QUEUED
                    || proposal.state == State.RUNNING) {
                if (command == Command.STOP) {
                    proposal.transition(State.STOPPED);
                } else if (!now.isBefore(proposal.deadline)) {
                    proposal.transition(State.TIMED_OUT);
                } else {
                    proposal.observe();
                }
            }
            return proposal.snapshot();
        }
    }

    /** Jenkins persists this marker on the run. Keep it independent of the user-facing proposal ID. */
    static final class VerificationMarker extends InvisibleAction {
        private final UUID correlationId = UUID.randomUUID();

        boolean matches(Actionable candidate) {
            VerificationMarker recorded = candidate.getAction(VerificationMarker.class);
            return recorded != null && correlationId.equals(recorded.correlationId);
        }
    }

    private static final class Proposal {
        final String id = UUID.randomUUID().toString();
        final VerificationMarker marker = new VerificationMarker();
        final String actor;
        final Job<?, ?> job;
        final String target;
        final int sourceNumber;
        final String configDigest;
        final Instant expires;
        final Instant retainUntil;
        State state = State.PENDING;
        Instant deadline;
        Queue.Item item;
        Run<?, ?> run;
        Result completedResult;

        Proposal(Run<?, ?> source, String actor, Instant now) throws IOException {
            this.actor = actor;
            job = source.getParent();
            target = job.getFullName();
            sourceNumber = source.getNumber();
            configDigest = DigestUtils.sha256Hex(job.getConfigFile().asString());
            expires = now.plus(APPROVAL_WINDOW);
            retainUntil = expires.plus(OBSERVATION_WINDOW).plus(Duration.ofMinutes(5));
        }

        private boolean stillEligible() {
            try {
                return job.hasPermission(Item.READ)
                        && eligible(job)
                        && target.equals(job.getFullName())
                        && Jenkins.get().getItemByFullName(target) == job
                        && configDigest.equals(
                                DigestUtils.sha256Hex(job.getConfigFile().asString()));
            } catch (IOException e) {
                // An unreadable configuration cannot be matched to the reviewed one.
                return false;
            }
        }

        void approve(Scheduler scheduler, Clock clock) {
            if (!stillEligible()) {
                transition(State.REJECTED);
                return;
            }
            scheduler.withQueueLock(() -> submit(scheduler, clock));
        }

        private void submit(Scheduler scheduler, Clock clock) {
            // Jenkins can merge a submission into another user's queued build and shorten its quiet period.
            // Check and schedule under the same queue lock so we leave that item untouched.
            var task = (ParameterizedJob<?, ?>) job;
            // Permissions, opt-in or configuration may have changed while waiting for the lock.
            if (Jenkins.get().getQueue().getItem(task) != null || !stillEligible()) {
                transition(State.REJECTED);
                return;
            }
            Instant now = clock.instant();
            if (!now.isBefore(expires)) {
                transition(State.EXPIRED);
                return;
            }
            deadline = now.plus(OBSERVATION_WINDOW);
            // Consume before submitting. Even if the scheduler throws after enqueueing, never submit twice.
            state = State.UNCERTAIN;
            ScheduleResult result;
            try {
                result = scheduler.schedule(task, new CauseAction(new Cause.UserIdCause()), marker);
            } catch (RuntimeException e) {
                audit();
                return;
            }
            if (!result.isCreated()) {
                // A refusal or an existing queue item is not a new verification build.
                transition(State.REJECTED);
                return;
            }
            item = result.getItem();
            transition(State.QUEUED);
        }

        private void reconcile() {
            Queue queue = Jenkins.get().getQueue();
            Queue.Task task = (Queue.Task) job;
            var match = Stream.concat(queue.getItems(task).stream(), queue.getLeftItems().stream())
                    .filter(candidate -> candidate.getTask() == task)
                    .filter(marker::matches)
                    .findFirst()
                    .orElse(null);
            if (match != null) {
                item = match;
                transition(State.QUEUED);
                return;
            }

            // Queue history is short-lived. Only a run carrying this exact marker is evidence.
            for (Run<?, ?> candidate : job.getBuilds().limit(RECENT_BUILD_LIMIT)) {
                if (candidate.getParent() == job
                        && candidate.getQueueId() != Run.QUEUE_ID_UNKNOWN
                        && (item == null || candidate.getQueueId() == item.getId())
                        && marker.matches(candidate)) {
                    run = candidate;
                    return;
                }
            }
        }

        void observe() {
            if (state == State.UNCERTAIN) {
                reconcile();
                if (state == State.UNCERTAIN && run == null) {
                    return;
                }
            }
            if (run == null) {
                var start = item.getFuture().getStartCondition();
                if (item.getFuture().isCancelled() || start.isCancelled()) {
                    transition(State.CANCELLED);
                    return;
                }
                if (!start.isDone()) {
                    return;
                }
                try {
                    if (!(start.get() instanceof Run<?, ?> build)
                            || build.getParent() != job
                            || build.getQueueId() != item.getId()) {
                        transition(State.UNCERTAIN);
                        return;
                    }
                    run = build;
                } catch (CancellationException e) {
                    transition(State.CANCELLED);
                    return;
                } catch (ExecutionException e) {
                    transition(State.UNCERTAIN);
                    return;
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return;
                }
            }
            // A running build can already have an intermediate result. Capture only the final value.
            completedResult = run.isBuilding() ? null : run.getResult();
            transition(completedResult == null ? State.RUNNING : State.COMPLETED);
        }

        void transition(State next) {
            if (state != next) {
                state = next;
                audit();
            }
        }

        private Long queueId() {
            if (run != null) {
                return run.getQueueId();
            }
            return item == null ? null : item.getId();
        }

        void audit() {
            LOGGER.log(
                    Level.INFO,
                    "Chatbot verification actor={0} target={1} source={2} state={3} queue={4} run={5} result={6}",
                    new Object[] {
                        actor,
                        target,
                        sourceNumber,
                        state,
                        queueId(),
                        run == null ? null : run.getNumber(),
                        completedResult
                    });
        }

        Map<String, Object> snapshot() {
            Map<String, Object> data = new LinkedHashMap<>();
            data.put("id", id);
            data.put("actor", actor);
            data.put("job", target);
            data.put("source", sourceNumber);
            data.put("expires", expires.toString());
            data.put("state", state.name());
            Long queueId = queueId();
            if (queueId != null) {
                data.put("queueId", queueId);
            }
            if (run != null) {
                data.put("build", run.getNumber());
                data.put("url", run.getUrl());
                if (completedResult != null) {
                    data.put("result", completedResult.toString());
                }
            }
            return data;
        }
    }
}
