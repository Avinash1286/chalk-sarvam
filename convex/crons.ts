import { cronJobs } from "convex/server";
import { internal } from "./_generated/api";

const crons = cronJobs();
crons.interval("recover skipped wakeups and expired leases", { minutes: 1 }, internal.jobs.recover);
export default crons;
