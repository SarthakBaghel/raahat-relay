/** Exercise the public simulation anonymously with a fresh browser profile. */
import {browserTrial} from "./browser_trial.mjs";
import {mkdtempSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import assert from "node:assert/strict";
const origin=process.argv[2] || "https://demo.d209yzxao6bz3h.amplifyapp.com/";
const out=mkdtempSync(join(tmpdir(),"relay-public-test-"));
const b=browserTrial({chrome:process.env.CHROME_BIN || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",fixture:{origin},out});
console.log("Screens",out);
async function test(width) {
  const p=await b.page(null,null,width);
  async function check(label){
    await b.text(p,label,"body",4500);
    await b.noOverflow(p);
  }
  try {
    await check("Two families. Four places.");
    await b.capture(p,"start-"+width+".png");
    await check("Reported occupancy");
    await b.click(p,"Volunteer"); await check("Wait for confirmation");
    await b.click(p,"Coordinator"); await check("Approve Raahat plan");
    for(const [action,label] of [
      ["Approve Raahat plan","Four places held"],["Accept at Shelter A","Accepted. Can they leave?"],
      ["Simulate A closing","Stay put."],["Offer four places at B","A new offer"],
      ["Reserve at Shelter B","Shelter B has the referral"],["Accept at Shelter B","One last check"],
      ["Request departure","Proceed together to Shelter B"],["Close B during travel","Manual review"],
      ["Return to departure","Proceed together to Shelter B"],["Confirm arrival at B","All four arrived together"],
      ["Compare allocations","15/15"], ["Nearest first","12/15"], ["Best fit","12/15"], ["Restart walkthrough","Two families. Four places."]
    ]) {await b.click(p,action); await check(label)}
    assert.equal(await b.evaluate(p,()=>performance.getEntriesByType("resource").some(r=>r.name.includes("/v1/runs/"))),false);
    await b.command("Page.reload",{ignoreCache:true},p.sessionId);
    await check("Two families. Four places.");
    console.log(width,"passed");
  } catch(e) {
    console.log(await b.evaluate(p,()=>document.body.innerText.slice(0,550)));
    throw e;
  } finally {await b.close(p)}
}
try {await test(1280);await test(360)} finally {b.browser.kill()}
