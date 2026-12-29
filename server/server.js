// Start:  npm start   (Hostinger sets PORT itself)
import { createApp } from "./src/app.js";
import * as db from "./src/db.js";

await db.init();
const port = Number(process.env.PORT || process.env.APP_PORT || 8000);
const host = process.env.APP_HOST || (process.env.PORT ? "0.0.0.0" : "127.0.0.1");
createApp().listen(port, host, () => console.log(`Listening on http://${host}:${port}`));
