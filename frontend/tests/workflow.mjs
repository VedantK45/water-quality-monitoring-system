import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const root = fileURLToPath(new URL("../../", import.meta.url));
if (!process.env.TEST_DATABASE_URL) throw new Error("Set TEST_DATABASE_URL for the isolated browser server.");
const email = process.env.TEST_SENSOR_OWNER_EMAIL;
const token = process.env.TEST_SENSOR_INGEST_TOKEN;
if (!email || !token) throw new Error("Set TEST_SENSOR_OWNER_EMAIL and TEST_SENSOR_INGEST_TOKEN for the browser fixture.");
const password = randomUUID();
const invitation = execFileSync(process.env.TEST_PYTHON || "python", ["-m","backend.cli","invite",email],{
  cwd:root,env:{...process.env,DATABASE_URL:process.env.TEST_DATABASE_URL},encoding:"utf8"
}).trim().split(" ").pop();
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH, channel:process.env.CHROME_PATH?undefined:"chrome",headless:true});
try {
  const page=await browser.newPage();
  const errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  await page.goto("http://127.0.0.1:8012/");
  await page.getByText("Have an invitation? Activate account").click();
  await page.getByLabel("Email address").fill(email);
  await page.locator('input[name=password]').fill(password);
  await page.getByLabel("Invitation code").fill(invitation);
  await page.getByRole("button",{name:"Create account"}).click();
  await page.getByRole("button",{name:"Manual refresh"}).waitFor();
  const posted = await page.request.post("http://127.0.0.1:8012/api/v1/sensor/readings", {
    headers: { Authorization: "Bearer " + token },
    data: { tds: 100, turbidity: 1.5, temperature: 10.8 },
  });
  assert.equal(posted.status(), 201, await posted.text());
  await page.getByRole("button",{name:"Manual refresh"}).click();
  await page.getByText("Water sample for browser verification.").waitFor();
  assert.equal(await page.getByText("pH level").count(), 0);
  const pdf = page.waitForResponse(response => response.url().endsWith("/pdf"));
  await page.getByRole("button",{name:"Show AI analysis"}).click();
  assert.equal((await pdf).headers()["content-type"], "application/pdf");
  await page.getByRole("dialog",{name:"AI analysis PDF"}).waitFor();
  await page.getByTitle("Water quality assessment PDF").waitFor();
  await page.getByRole("button",{name:"Close",exact:true}).click();
  await page.getByRole("button",{name:"Report history"}).click();
  const dateInput = page.getByLabel("Measurement date (IST)");
  await dateInput.fill("2025-01-01");
  await page.getByText("No readings for this date.").waitFor();
  const { measured_at } = await posted.json();
  const dateParts = new Intl.DateTimeFormat("en-GB", {
    year:"numeric",month:"2-digit",day:"2-digit",timeZone:"Asia/Kolkata",
  }).formatToParts(new Date(measured_at));
  const fields = Object.fromEntries(dateParts.map(part => [part.type, part.value]));
  await dateInput.fill(`${fields.year}-${fields.month}-${fields.day}`);
  await page.getByRole("button",{name:"View",exact:true}).click();
  await page.getByText("Water sample for browser verification.").waitFor();
  assert.ok(await page.getByText(/Measured .*IST/).isVisible());
  await page.reload();
  await page.getByRole("heading",{name:"Report history"}).waitFor();
  await page.getByRole("button",{name:"Sign out"}).click();
  await page.getByRole("heading",{name:"Welcome back"}).waitFor();
  await page.setViewportSize({width:390,height:844});
  await page.getByLabel("Email address").fill(email);
  await page.locator('input[name=password]').fill(password);
  await page.getByRole("button",{name:"Sign in",exact:true}).click();
  await page.getByRole("heading",{name:"Overview"}).waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.deepEqual(errors,[]);
  console.log("Browser workflow passed: enrollment, sensor ingestion, manual refresh, PDF, date-filtered history, session restoration, logout and mobile login.");
} finally {await browser.close()}

