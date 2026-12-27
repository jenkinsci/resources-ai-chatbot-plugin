package io.jenkins.plugins.chatbot.verification;

import static io.jenkins.plugins.chatbot.verification.VerificationService.Command.APPROVE;
import static io.jenkins.plugins.chatbot.verification.VerificationService.Command.DECLINE;
import static io.jenkins.plugins.chatbot.verification.VerificationService.Command.STATUS;
import static io.jenkins.plugins.chatbot.verification.VerificationService.Command.STOP;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import hudson.model.Action;
import hudson.model.FreeStyleBuild;
import hudson.model.FreeStyleProject;
import hudson.model.Item;
import hudson.model.ParametersDefinitionProperty;
import hudson.model.Queue;
import hudson.model.Result;
import hudson.model.StringParameterDefinition;
import hudson.model.User;
import hudson.model.queue.ScheduleResult;
import hudson.security.ACL;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import jenkins.model.Jenkins;
import jenkins.model.ParameterizedJobMixIn.ParameterizedJob;
import net.sf.json.JSONObject;
import org.htmlunit.HttpMethod;
import org.htmlunit.WebRequest;
import org.htmlunit.WebResponse;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.jvnet.hudson.test.FailureBuilder;
import org.jvnet.hudson.test.JenkinsRule;
import org.jvnet.hudson.test.MockAuthorizationStrategy;
import org.jvnet.hudson.test.TestBuilder;
import org.jvnet.hudson.test.junit.jupiter.WithJenkins;
import org.kohsuke.stapler.HttpResponses;
import org.kohsuke.stapler.StaplerRequest2;

@WithJenkins
class VerificationServiceTest {
    private JenkinsRule j;
    private FreeStyleProject job;
    private FreeStyleBuild source;
    private Queue queue;
    private final TestClock clock = new TestClock();
    private final AtomicInteger attempts = new AtomicInteger();
    private VerificationService service;

    @BeforeEach
    void setUp(JenkinsRule rule) throws Exception {
        j = rule;
        job = j.createFreeStyleProject("verify");
        job.getBuildersList().add(new FailureBuilder());
        source = job.scheduleBuild2(0).get(30, TimeUnit.SECONDS);
        job.getBuildersList().clear();
        job.setQuietPeriod(0);
        queue = j.jenkins.getQueue();
        service = new VerificationService(clock, (task, actions) -> {
            attempts.incrementAndGet();
            return queue.schedule2(task, task.getQuietPeriod(), actions);
        });
    }

    private void allow(String name) {
        VerificationConfiguration.get()
                .configure((StaplerRequest2) null, new JSONObject().element("verificationJobs", name));
    }

    private String propose() throws Exception {
        return (String) service.propose(source).get("id");
    }

    private String state(String id, VerificationService.Command command) throws Exception {
        return (String) service.update(source, id, command).get("state");
    }

    @Test
    void disabledByDefaultAndOnlyExactNonParameterizedJobsAreEligible() throws Exception {
        assertThrows(HttpResponses.HttpResponseException.class, this::propose);
        allow("folder/verify");
        assertThrows(HttpResponses.HttpResponseException.class, this::propose);
        allow("verify");
        job.addProperty(new ParametersDefinitionProperty(new StringParameterDefinition("branch", "main")));
        assertThrows(HttpResponses.HttpResponseException.class, this::propose);
        assertEquals(0, attempts.get());
    }

    @Test
    void declineExpiryOptOutAndConfigurationChangesNeverSubmit() throws Exception {
        allow("verify");
        String declined = propose();
        assertEquals("DECLINED", state(declined, DECLINE));
        assertEquals("DECLINED", state(declined, APPROVE));
        String expired = propose();
        clock.advance(Duration.ofMinutes(2));
        assertEquals("EXPIRED", state(expired, APPROVE));
        String changed = propose();
        job.setDescription("Changed after review");
        assertEquals("REJECTED", state(changed, APPROVE));
        String removed = propose();
        allow("");
        assertEquals("REJECTED", state(removed, APPROVE));
        assertEquals(0, attempts.get());
    }

    @Test
    void bindsActorAndSourceAndRechecksPermissions() throws Exception {
        allow("verify");
        var other = j.buildAndAssertSuccess(job);
        j.jenkins.setSecurityRealm(j.createDummySecurityRealm());
        j.jenkins.setAuthorizationStrategy(new MockAuthorizationStrategy()
                .grant(Jenkins.READ)
                .onRoot()
                .toAuthenticated()
                .grant(Item.READ, Item.BUILD)
                .onItems(job)
                .toAuthenticated());
        var alice = User.getById("alice", true).impersonate2();
        String id;
        try (var ignored = ACL.as2(alice)) {
            id = propose();
            assertThrows(HttpResponses.HttpResponseException.class, () -> service.update(other, id, APPROVE));
            assertThrows(org.springframework.security.access.AccessDeniedException.class, () -> allow("other"));
        }
        try (var ignored = ACL.as2(User.getById("bob", true).impersonate2())) {
            assertThrows(HttpResponses.HttpResponseException.class, () -> state(id, APPROVE));
            assertThrows(HttpResponses.HttpResponseException.class, () -> state(id, STATUS));
        }
        j.jenkins.setAuthorizationStrategy(new MockAuthorizationStrategy()
                .grant(Jenkins.READ)
                .onRoot()
                .toAuthenticated()
                .grant(Item.READ)
                .onItems(job)
                .toAuthenticated());
        try (var ignored = ACL.as2(alice)) {
            assertEquals("REJECTED", state(id, APPROVE));
        }
        assertEquals(0, attempts.get());
    }

    @Test
    void rechecksOptInConfigurationAndPermissionsAfterWaitingForQueueLock() throws Exception {
        allow("verify");
        j.jenkins.setSecurityRealm(j.createDummySecurityRealm());
        j.jenkins.setAuthorizationStrategy(new MockAuthorizationStrategy()
                .grant(Jenkins.READ)
                .onRoot()
                .toAuthenticated()
                .grant(Item.READ, Item.BUILD)
                .onItems(job)
                .toAuthenticated());
        var alice = User.getById("alice", true).impersonate2();
        var change = new AtomicReference<Runnable>();
        service = new VerificationService(clock, new VerificationService.Scheduler() {
            @Override
            public void withQueueLock(Runnable submit) {
                // Simulate an administrator change after preflight, immediately before taking the real lock.
                try (var ignored = ACL.as2(ACL.SYSTEM2)) {
                    change.get().run();
                }
                Queue.withLock(submit);
            }

            @Override
            public ScheduleResult schedule(ParameterizedJob<?, ?> task, Action... actions) {
                attempts.incrementAndGet();
                return ScheduleResult.refused();
            }
        });
        change.set(() -> allow(""));
        try (var ignored = ACL.as2(alice)) {
            assertEquals("REJECTED", state(propose(), APPROVE));
        }
        allow("verify");
        change.set(() -> {
            try {
                job.setDescription("Edited during approval");
            } catch (java.io.IOException e) {
                throw new AssertionError(e);
            }
        });
        try (var ignored = ACL.as2(alice)) {
            assertEquals("REJECTED", state(propose(), APPROVE));
        }
        change.set(() -> j.jenkins.setAuthorizationStrategy(new MockAuthorizationStrategy()
                .grant(Jenkins.READ)
                .onRoot()
                .toAuthenticated()
                .grant(Item.READ)
                .onItems(job)
                .toAuthenticated()));
        try (var ignored = ACL.as2(alice)) {
            assertEquals("REJECTED", state(propose(), APPROVE));
        }
        assertEquals(0, attempts.get());
    }

    @Test
    void oneActorCannotExhaustCapacityForOthers() throws Exception {
        allow("verify");
        j.jenkins.setSecurityRealm(j.createDummySecurityRealm());
        var alice = User.getById("alice", true).impersonate2();
        try (var ignored = ACL.as2(alice)) {
            for (int i = 0; i < VerificationService.PER_ACTOR_CAPACITY; i++) {
                propose();
            }
            assertThrows(HttpResponses.HttpResponseException.class, this::propose);
        }
        try (var ignored = ACL.as2(User.getById("bob", true).impersonate2())) {
            assertEquals("PENDING", state(propose(), STATUS));
        }
        clock.advance(Duration.ofHours(2));
        try (var ignored = ACL.as2(alice)) {
            assertEquals("PENDING", state(propose(), STATUS));
        }
        assertEquals(0, attempts.get());
    }

    @Test
    void simultaneousApprovalsFollowOnlyTheReturnedQueueItem() throws Exception {
        allow("verify");
        String id = propose();
        var barrier = new CyclicBarrier(2);
        var executor = Executors.newFixedThreadPool(2);
        var user = Jenkins.getAuthentication2();
        Callable<Map<String, Object>> click = () -> {
            try (var ignored = ACL.as2(user)) {
                barrier.await(10, TimeUnit.SECONDS);
                return service.update(source, id, APPROVE);
            }
        };
        try {
            var first = executor.submit(click);
            var second = executor.submit(click);
            var response = first.get(30, TimeUnit.SECONDS);
            assertNotNull(response.get("queueId"));
            assertEquals(
                    response.get("queueId"), second.get(30, TimeUnit.SECONDS).get("queueId"));
            j.waitUntilNoActivity();
            FreeStyleBuild verification = job.getBuildByNumber(2);
            assertEquals(verification.getQueueId(), response.get("queueId"));
            j.buildAndAssertSuccess(job);
            var result = service.update(source, id, APPROVE);
            assertEquals("COMPLETED", result.get("state"));
            assertEquals(verification.getNumber(), result.get("build"));
            assertEquals(verification.getUrl(), result.get("url"));
            assertEquals("SUCCESS", result.get("result"));
            assertEquals(1, attempts.get());
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void reconcilesLostResponseAndDetectsQueueCancellation() throws Exception {
        allow("verify");
        service = new VerificationService(clock, (task, actions) -> {
            attempts.incrementAndGet();
            queue.schedule2(task, 600, actions);
            throw new IllegalStateException("Response lost after submission");
        });
        String id = propose();
        assertEquals("QUEUED", state(id, APPROVE));
        assertEquals("QUEUED", state(id, APPROVE));
        assertTrue(queue.cancel(job));
        assertEquals("CANCELLED", state(id, STATUS));
        assertEquals(1, attempts.get());
    }

    @Test
    void recoversOnlyTheMarkedRunAfterQueueHistoryExpires() throws Exception {
        allow("verify");
        var submitted = new AtomicReference<Action[]>();
        service = new VerificationService(clock, (task, actions) -> {
            attempts.incrementAndGet();
            submitted.set(actions);
            throw new IllegalStateException("No queue response yet");
        });
        String id = propose();
        assertEquals("UNCERTAIN", state(id, APPROVE));

        // A different verification of the same job is insufficient, even if it is the only recent run.
        job.scheduleBuild2(0, new VerificationService.VerificationMarker()).get(30, TimeUnit.SECONDS);
        queue.clearLeftItems();
        assertEquals("UNCERTAIN", state(id, STATUS));

        // Make the original submission visible only after the first reconciliation attempt.
        var item = queue.schedule2(job, 0, submitted.get()).getItem();
        var verified = (FreeStyleBuild) item.getFuture().get(30, TimeUnit.SECONDS);
        assertNotNull(verified.getAction(VerificationService.VerificationMarker.class));
        job.scheduleBuild2(0, new VerificationService.VerificationMarker()).get(30, TimeUnit.SECONDS);
        queue.clearLeftItems();

        var result = service.update(source, id, STATUS);
        assertEquals("COMPLETED", result.get("state"));
        assertEquals(verified.getNumber(), result.get("build"));
        assertEquals(item.getId(), result.get("queueId"));
        assertEquals("SUCCESS", result.get("result"));
        assertEquals(result, service.update(source, id, APPROVE));
        assertEquals(1, attempts.get());
    }

    @Test
    void uncertainSubmissionDoesNotRetryOrAdoptAnUnrelatedBuild() throws Exception {
        allow("verify");
        job.scheduleBuild2(600);
        assertEquals("REJECTED", state(propose(), APPROVE));
        assertEquals(0, attempts.get());
        assertTrue(queue.cancel(job));
        service = new VerificationService(clock, (task, actions) -> {
            attempts.incrementAndGet();
            throw new IllegalStateException("Unknown scheduling outcome");
        });
        String id = propose();
        assertEquals("UNCERTAIN", state(id, APPROVE));
        job.scheduleBuild2(600);
        assertEquals("UNCERTAIN", state(id, APPROVE));
        assertEquals(1, attempts.get());
        assertTrue(queue.cancel(job));
    }

    @Test
    void stoppingAndTimingOutDoNotCancelTheBuild() throws Exception {
        allow("verify");
        job.setQuietPeriod(600);
        String id = propose();
        assertEquals("QUEUED", state(id, APPROVE));
        assertEquals("STOPPED", state(id, STOP));
        assertTrue(queue.cancel(job)); // Still queued until the test explicitly cancels it.
        id = propose();
        assertEquals("QUEUED", state(id, APPROVE));
        clock.advance(Duration.ofHours(1));
        assertEquals("TIMED_OUT", state(id, STATUS));
        assertTrue(queue.cancel(job));
    }

    @Test
    void stopObservingRunningBuildAllowsItToFinish() throws Exception {
        allow("verify");
        var started = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        job.getBuildersList().add(TestBuilder.of((build, launcher, listener) -> {
            build.setResult(Result.SUCCESS);
            started.countDown();
            assertTrue(release.await(30, TimeUnit.SECONDS));
        }));
        String id = propose();
        try {
            state(id, APPROVE);
            assertTrue(started.await(30, TimeUnit.SECONDS));
            var running = service.update(source, id, STATUS);
            assertEquals("RUNNING", running.get("state"));
            assertFalse(running.containsKey("result"));
            assertEquals("STOPPED", state(id, STOP));
        } finally {
            release.countDown();
        }
        j.waitUntilNoActivity();
        j.assertBuildStatusSuccess(job.getBuildByNumber(2));
        var stopped = service.update(source, id, STATUS);
        assertEquals("STOPPED", stopped.get("state"));
        assertFalse(stopped.containsKey("result"));
    }

    @Test
    void onlyExplicitCrumbProtectedApprovalCanSchedule() throws Exception {
        allow("verify");
        j.jenkins.setSecurityRealm(j.createDummySecurityRealm());
        j.jenkins.setAuthorizationStrategy(new MockAuthorizationStrategy()
                .grant(Jenkins.READ)
                .onRoot()
                .toAuthenticated()
                .grant(Item.READ, Item.BUILD)
                .onItems(job)
                .to("alice"));
        var client = j.createWebClient();
        client.getOptions().setCssEnabled(false);
        client.login("alice");
        String base = j.getURL() + source.getUrl() + "chatbot-verification/";
        var pending = data(request(client, base + "propose", HttpMethod.POST, true));
        assertEquals("alice", pending.getString("actor"));
        assertEquals("PENDING", pending.getString("state"));
        String id = pending.getString("id");
        String approval = base + "approve?id=" + id;
        assertEquals(404, request(client, approval, HttpMethod.GET, false).getStatusCode());
        assertEquals(403, request(client, approval, HttpMethod.POST, false).getStatusCode());
        assertEquals(
                "PENDING",
                data(request(client, base + "status?id=" + id + "&message=approve", HttpMethod.POST, true))
                        .getString("state"));
        assertEquals(1, job.getLastBuild().getNumber());
        assertFalse(queue.contains(job));
        var approved = data(request(client, approval, HttpMethod.POST, true));
        assertTrue(approved.has("queueId"));
        j.waitUntilNoActivity();
        var replay = data(request(client, approval, HttpMethod.POST, true));
        assertEquals(approved.getLong("queueId"), replay.getLong("queueId"));
        assertEquals("COMPLETED", replay.getString("state"));
        assertEquals(2, job.getLastBuild().getNumber());
    }

    private static WebResponse request(JenkinsRule.WebClient client, String url, HttpMethod method, boolean crumb)
            throws Exception {
        WebRequest request = new WebRequest(URI.create(url).toURL(), method);
        return client.loadWebResponse(crumb ? client.addCrumb(request) : request);
    }

    private static JSONObject data(WebResponse response) {
        assertEquals(200, response.getStatusCode(), response::getContentAsString);
        return JSONObject.fromObject(response.getContentAsString()).getJSONObject("data");
    }

    private static final class TestClock extends Clock {
        private Instant now = Instant.EPOCH;

        void advance(Duration delta) {
            now = now.plus(delta);
        }

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return Clock.fixed(now, zone);
        }

        @Override
        public Instant instant() {
            return now;
        }
    }
}
