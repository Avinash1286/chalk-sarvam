import { cronJobs } from "convex/server";
import { internal } from "./_generated/api";

const crons = cronJobs();
crons.interval("fail abandoned learning paths", { minutes: 1 }, internal.paths.expire);
crons.interval("fail abandoned document claims", { minutes: 1 }, internal.documents.expire);
crons.interval("expire voice", { seconds: 30 }, internal.dictation.expire);
crons.interval("recover skipped wakeups and expired leases", { minutes: 1 }, internal.jobs.recover);
crons.interval("remove expired sessions", { minutes: 5 }, internal.sessions.expire);
crons.interval("sweep abandoned uploads", { minutes: 5 }, internal.storage.sweep);
export default crons;
