// ✍️ Claude · 2026-12-15. stdin: /api/board JSON. stdout: {agent: status}.
import { officeRuby, officeGrok } from "./public/office-model.js";
import { statuses } from "./public/status.js";
let text = "";
for await (const chunk of process.stdin) text += chunk;
process.stdout.write(JSON.stringify(statuses(JSON.parse(text), officeRuby, officeGrok)));
