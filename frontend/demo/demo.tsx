import { useState } from "react";
import { createRoot } from "react-dom/client";
import { CoordinatorView } from "../src/coordinator";
import { CaretakerView, VolunteerView } from "../src/roleViews";
import { roleLabel, ist } from "../src/trial";
import type { Board, Plan, History, Directory, RunWrite, Action } from "../src/trial";
import data from "./frames.json";
import "../src/style.css";
import "./demo.css";

type Step = keyof typeof data.frames;
type View = "coordinator" | "volunteer" | "caretaker";
type Frame = Record<View, Board> & {time: string; plan: Plan; events: History["events"]};
type Scene = {role: View; title: string; text: string; next: Step; button: string; action?: Action};
const scenes: Record<Step,Scene> = {
  start: {role:"coordinator", title:"Two families. Four places.", text:"Shelter A can take one family of four. Meera’s family (F4) asked first. Reserve all four places together and see what the volunteer sees.", next:"held",button:"Reserve four places"},
  held: {role:"caretaker", title:"Four places held for Meera", text:"A second approval cannot claim these places. The other family (G4) is still waiting. Shelter A’s caretaker must now accept F4.", next:"accepted",button:"Accept at Shelter A",action:"accept"},
  accepted: {role:"volunteer",title:"Accepted. Can they leave?",text:"Nisha, the volunteer, still needs departure confirmation. See what happens if Shelter A closes before she can leave with Meera.", next:"closed",button:"Simulate A closing"},
  closed: {role:"volunteer",title:"Stay put. Keep the queue position.",text:"The reservation is released. Meera’s original request time stays intact. Nisha sees a wait instruction and no directions.",next:"backup",button:"Offer four places at B"},
  backup: {role:"coordinator",title:"A new offer at Shelter B",text:"Meera retains priority. The old approval cannot be reused. A coordinator needs to reserve the new places for all four people.",next:"heldB",button:"Reserve at Shelter B"},
  heldB: {role:"caretaker",title:"Shelter B has the referral",text:"The caretaker checks that all four family members can be received together. Directions stay hidden until departure is confirmed.",next:"acceptedB",button:"Accept at Shelter B",action:"accept"},
  acceptedB: {role:"volunteer",title:"One last check before travel",text:"Shelter B has accepted the family. Nisha requests departure so the service can check the offer and reservation one last time.",next:"travel",button:"Request departure",action:"depart"},
  travel: {role:"volunteer",title:"The family can leave together",text:"Nisha now sees Shelter B. Record the family’s arrival, or try closing the shelter while they’re on the way.",next:"arrived",button:"Confirm arrival at B",action:"arrive"},
  arrived: {role:"volunteer",title:"All four arrived together",text:"The caretaker recorded one arrival for the whole family. The second family remains in the queue for a separate offer.",next:"compare",button:"Compare allocations"},
  review: {role:"coordinator",title:"The family is already on the way",text:"The four places remain committed. A coordinator must contact the family and caretaker before the case can be resolved.",next:"travel",button:"Return to departure"},
  compare: {role:"coordinator",title:"Same capacity, different plans",text:"In this separate simulation, shelters have seven and eight places. Switch between Raahat, Nearest first and Best fit below to see which families fit.",next:"start",button:"Restart walkthrough"},
};
const path: Step[] = ["start","held","accepted","closed","backup","heldB","acceptedB","travel","arrived"];
const repo = "https://github.com/SarthakBaghel/raahat-relay";
function Demo() {
  const [step, setStep] = useState<Step>("start");
  const scene = scenes[step];
  const [role, setRole] = useState<View>("coordinator");
  const frame = data.frames[step] as unknown as Frame;
  function go(id:Step) {
    setStep(id);
    setRole(scenes[id].role);
    window.scrollTo(0,0);
  }
  const index = path.indexOf(step);
  const now = Date.parse(frame.time);
  const raw = frame[role];
  const allowed = (raw.permittedActions.F4 ?? []).filter(action => action === scene.action);
  const board: Board = {...raw, serverTime:frame.time, permittedActions:{F4:allowed},
    directory: role === "coordinator" ? data.directory as Directory : undefined};
  const write:RunWrite = async (route, _method, body) => {
    if ((route === "plans/approve" && (step === "start" || step === "backup")) ||
       (route === "groups/F4/actions" && scene.action && body.action === scene.action)) go(scene.next);
  };
  const props = {board,now,replay:true,blocked:step==="compare",write};
  const history = {events:frame.events,throughVersion:board.version,nextAfterVersion:null};
  return <main className="demo">
    <header className="brand">
      <div className="identity"><svg width="39" height="39" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="12" fill="#143649"/><path d="M7 21 20 10 33 21M13 21v9h14v-9" fill="none" stroke="#ffca62" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/><circle cx="20" cy="21" r="3" fill="white"/></svg>Raahat Relay</div>
      <nav><a href="https://youtu.be/6U37p90XFVc" target="_blank" rel="noreferrer">▶ Watch 2:45</a><a href={repo} target="_blank" rel="noreferrer">GitHub ↗</a></nav>
    </header>
    <section className="guide">
      <div className="topline"><span>Delhi · Interactive simulation</span><button className="reset" onClick={()=>go("start")}>↻ Restart</button></div>
      <div aria-live="polite"><h1>{scene.title}</h1><p>{scene.text}</p></div>
      <div className="moves">
        {index>0 && <button className="ghost" onClick={()=>go(path[index-1])}>Back</button>}
        <button className="next" onClick={()=>go(scene.next)}>{scene.button} →</button>
        {step==="travel" && <button className="ghost" onClick={()=>go("review")}>Close B during travel</button>}
        {step==="start" && <button className="ghost" onClick={()=>go("compare")}>Compare allocations</button>}
        {step==="arrived" && <button className="ghost" onClick={()=>go("review")}>What if B closed en route?</button>}
        {index>=0 && <span className="steps">Step {index+1} of {path.length}</span>}
      </div>
      {index>=0 && <div className="progress"><i style={{width:((index+1)*100/path.length)+"%"}} /></div>}
    </section>
    <div className="switcher">
      <div className="roles" role="group" aria-label="View as">{(["coordinator","caretaker","volunteer"] as View[]).filter(key=>step!=="compare"||key==="coordinator").map(key=>
        <button key={key} aria-pressed={role===key} onClick={()=>setRole(key)}>{roleLabel[frame[key].role]}</button>)}</div>
      <small>Replay · {ist(frame.time)} · No live bookings</small>
    </div>
    <div key={step+role}>
      {role==="coordinator" && <CoordinatorView {...props} plan={{...frame.plan,serverTime:frame.time}} history={history} />}
      {role==="volunteer" && <VolunteerView {...props} unsafeToTravel={false} />}
      {role==="caretaker" && <CaretakerView {...props} offerReview={null} discardOfferReview={()=>{}} />}
    </div>
    <footer><strong>How this demo works</strong><p>Explore simulated cases generated by the Raahat Relay backend. This replay runs in your browser on AWS Amplify. The private trial uses API Gateway, Lambda and DynamoDB. Delhi’s historical occupancy data cannot confirm a vacancy tonight.</p>
      <div className="links"><a href={repo+"/blob/main/evidence/aws-trace.md"} target="_blank" rel="noreferrer">AWS test results ↗</a><a href={repo+"/blob/main/evidence/shelter-snapshot.md"} target="_blank" rel="noreferrer">DUSIB records ↗</a></div></footer>
  </main>;
}
createRoot(document.getElementById("root")!).render(<Demo />);
