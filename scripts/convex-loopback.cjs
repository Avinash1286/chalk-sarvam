// Loaded only by our local Convex CLI process. The pinned CLI does not
// forward --interface, and the executable otherwise listens on every adapter.
const child = require("node:child_process");
const { basename } = require("node:path");

function localOnly(spawn) {
  return function (command, args, ...rest) {
    if (
      typeof command === "string" &&
      /^convex-local-backend(?:\.exe)?$/i.test(basename(command)) &&
      Array.isArray(args)
    ) {
      // Fail closed if a future CLI starts setting the interface itself.
      // Never log the command line. It contains the local instance secret.
      if (args.some((value) => /^(?:--interface(?:=|$)|-i)/.test(value))) {
        throw new Error("Check the local Convex CLI interface setting.");
      }
      args = ["--interface", "127.0.0.1", ...args];
    }
    return spawn.call(this, command, args, ...rest);
  };
}

module.exports = localOnly;
if (process.argv[1] && /[/\\]convex[/\\]bin[/\\]main\.js$/.test(process.argv[1])) {
  child.spawn = localOnly(child.spawn);
}
