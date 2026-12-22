// e2e/cognito.mjs listens on 127.0.0.1, which nothing outside its container can reach.
// Loaded before it with --import, this has it listen on every address.
import { Server } from "node:net";

const listen = Server.prototype.listen;
Server.prototype.listen = function (port, _host, ...rest) {
  return listen.call(this, port, "0.0.0.0", ...rest);
};
