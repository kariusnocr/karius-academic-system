package io.github.kariusnocr.kas;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.PersistableBundle;

import org.json.JSONObject;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Dich vu dong bo nen Wi-Fi LAN 2 chieu (PC <-> Android Delta Sync) cho KAS v2.3.0.
 * Su dung JobScheduler he thong (Android API 26-35, chi chay tren Wi-Fi khong tinh phi).
 */
public class KasSyncJobService extends JobService {
    public static final int SYNC_JOB_ID = 23001;
    private static final String PREFS_NAME = "kas_android_prefs";
    private static final String KEY_SYNC_REMOTE_URL = "sync_remote_url";
    private static final String KEY_SYNC_LAN_TOKEN = "sync_lan_token";
    private static final String KEY_SYNC_PINNED_ONLY = "sync_pinned_only";
    private static final String KEY_SYNC_LOCAL_URL = "sync_local_url";

    public static boolean schedulePeriodicSync(
            Context ctx,
            int intervalMinutes,
            String localServerUrl,
            String remoteUrl,
            String lanToken,
            boolean pinnedOnly
    ) {
        try {
            SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
            prefs.edit()
                    .putString(KEY_SYNC_LOCAL_URL, localServerUrl != null ? localServerUrl : "http://127.0.0.1:8765")
                    .putString(KEY_SYNC_REMOTE_URL, remoteUrl != null ? remoteUrl : "")
                    .putString(KEY_SYNC_LAN_TOKEN, lanToken != null ? lanToken : "")
                    .putBoolean(KEY_SYNC_PINNED_ONLY, pinnedOnly)
                    .apply();

            JobScheduler scheduler = (JobScheduler) ctx.getSystemService(Context.JOB_SCHEDULER_SERVICE);
            if (scheduler == null) {
                return false;
            }
            long periodMs = Math.max(15L, intervalMinutes) * 60L * 1000L;
            PersistableBundle extras = new PersistableBundle();
            extras.putString("remote_url", remoteUrl != null ? remoteUrl : "");
            extras.putInt("pinned_only", pinnedOnly ? 1 : 0);

            JobInfo job = new JobInfo.Builder(SYNC_JOB_ID, new ComponentName(ctx, KasSyncJobService.class))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
                    .setPeriodic(periodMs)
                    .setPersisted(false)
                    .setExtras(extras)
                    .build();
            return scheduler.schedule(job) == JobScheduler.RESULT_SUCCESS;
        } catch (Exception e) {
            return false;
        }
    }

    public static void cancelPeriodicSync(Context ctx) {
        try {
            JobScheduler scheduler = (JobScheduler) ctx.getSystemService(Context.JOB_SCHEDULER_SERVICE);
            if (scheduler != null) {
                scheduler.cancel(SYNC_JOB_ID);
            }
        } catch (Exception ignored) {
        }
    }

    @Override
    public boolean onStartJob(final JobParameters params) {
        new Thread(() -> {
            boolean needsReschedule = false;
            HttpURLConnection conn = null;
            try {
                SharedPreferences prefs = getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
                String localBase = prefs.getString(KEY_SYNC_LOCAL_URL, "http://127.0.0.1:8765");
                String remoteUrl = prefs.getString(KEY_SYNC_REMOTE_URL, "");
                String lanToken = prefs.getString(KEY_SYNC_LAN_TOKEN, "");
                boolean pinnedOnly = prefs.getBoolean(KEY_SYNC_PINNED_ONLY, true);

                if (remoteUrl == null || remoteUrl.trim().isEmpty()) {
                    jobFinished(params, false);
                    return;
                }

                JSONObject payload = new JSONObject();
                payload.put("remote_url", remoteUrl.trim());
                payload.put("lan_token", lanToken != null ? lanToken : "");
                payload.put("execute", true);
                payload.put("pinned_only", pinnedOnly);
                payload.put("sync_metadata", true);

                URL endpoint = new URL(localBase.replaceAll("/+$", "") + "/api/sync/lan/run");
                conn = (HttpURLConnection) endpoint.openConnection();
                conn.setRequestMethod("POST");
                conn.setDoOutput(true);
                conn.setConnectTimeout(10000);
                conn.setReadTimeout(45000);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                byte[] body = payload.toString().getBytes(StandardCharsets.UTF_8);
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(body);
                }
                int code = conn.getResponseCode();
                needsReschedule = (code >= 500);
            } catch (Exception e) {
                needsReschedule = true;
            } finally {
                if (conn != null) {
                    try {
                        conn.disconnect();
                    } catch (Exception ignored) {
                    }
                }
                jobFinished(params, needsReschedule);
            }
        }, "kas-bg-lan-sync").start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return true;
    }
}
