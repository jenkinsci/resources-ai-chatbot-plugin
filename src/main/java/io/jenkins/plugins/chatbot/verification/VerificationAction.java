package io.jenkins.plugins.chatbot.verification;

import hudson.Extension;
import hudson.model.Action;
import hudson.model.InvisibleAction;
import hudson.model.Result;
import hudson.model.Run;
import hudson.util.HttpResponses;
import java.io.IOException;
import java.time.Clock;
import java.util.Collection;
import java.util.List;
import jenkins.model.Jenkins;
import jenkins.model.TransientActionFactory;
import org.kohsuke.stapler.HttpResponse;
import org.kohsuke.stapler.QueryParameter;
import org.kohsuke.stapler.verb.POST;

/** Build-scoped Stapler endpoints. The URL resolves the source run, never a client-supplied job URL. */
public final class VerificationAction extends InvisibleAction {
    private final Run<?, ?> source;
    private final VerificationService service;

    private VerificationAction(Run<?, ?> source, VerificationService service) {
        this.source = source;
        this.service = service;
    }

    @Extension
    public static final class Factory extends TransientActionFactory<Run> {
        private final VerificationService service = new VerificationService(
                Clock.systemUTC(),
                (job, actions) -> Jenkins.get().getQueue().schedule2(job, job.getQuietPeriod(), actions));

        @Override
        public Class<Run> type() {
            return Run.class;
        }

        @Override
        public Collection<? extends Action> createFor(Run run) {
            if (run.isBuilding() || run.getResult() != Result.FAILURE) {
                return List.of();
            }
            return List.of(new VerificationAction(run, service));
        }
    }

    @Override
    public String getUrlName() {
        return "chatbot-verification";
    }

    @POST
    public HttpResponse doPropose() throws IOException {
        return HttpResponses.okJSON(service.propose(source));
    }

    @POST
    public HttpResponse doApprove(@QueryParameter String id) throws IOException {
        return HttpResponses.okJSON(service.update(source, id, VerificationService.Command.APPROVE));
    }

    @POST
    public HttpResponse doDecline(@QueryParameter String id) throws IOException {
        return HttpResponses.okJSON(service.update(source, id, VerificationService.Command.DECLINE));
    }

    @POST
    public HttpResponse doStatus(@QueryParameter String id) throws IOException {
        return HttpResponses.okJSON(service.update(source, id, VerificationService.Command.STATUS));
    }

    @POST
    public HttpResponse doStop(@QueryParameter String id) throws IOException {
        return HttpResponses.okJSON(service.update(source, id, VerificationService.Command.STOP));
    }
}
