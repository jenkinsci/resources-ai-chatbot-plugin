package io.jenkins.plugins.chatbot.verification;

import hudson.Extension;
import hudson.ExtensionList;
import jenkins.model.GlobalConfiguration;
import jenkins.model.Jenkins;
import net.sf.json.JSONObject;
import org.kohsuke.stapler.StaplerRequest2;

/** Only administrators can opt a job in. Empty by default, with no patterns or URL expansion. */
@Extension
public final class VerificationConfiguration extends GlobalConfiguration {
    private volatile String verificationJobs = "";

    public VerificationConfiguration() {
        load();
    }

    static VerificationConfiguration get() {
        return ExtensionList.lookupSingleton(VerificationConfiguration.class);
    }

    public String getVerificationJobs() {
        return verificationJobs;
    }

    boolean allows(String fullName) {
        return verificationJobs.lines().map(String::strip).anyMatch(fullName::equals);
    }

    @Override
    public boolean configure(StaplerRequest2 request, JSONObject json) {
        Jenkins.get().checkPermission(Jenkins.ADMINISTER);
        verificationJobs = json.optString("verificationJobs", "");
        save();
        return true;
    }
}
