"use client";
import { useState } from "react";
import { Accordion as AccordionPrimitive } from "@base-ui/react/accordion";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Mockup } from "./site";
const faq=[["Does a person review every reply?","You decide. Replies that pass the gate can send on their own. Anything uncertain, uncovered or in a blocked category is held. You can also start in shadow mode, where drafts are made but nothing is sent."],["What happens when the knowledge base has no answer?","The draft says what it could not answer, the issue is held for a person, and Triax does not fill the gap with a guess."],["Where do answers come from?","From the documents you upload and the tools you connect. Every draft lists the sources it used."],["Which tools can I connect?","Gmail, Slack, Shopify, Stripe, HubSpot, Ship24, and your own REST API or SQL database. Setup and approval requirements vary by provider."],["How is my data kept apart from other customers?","Every query is scoped to your workspace, and automated tests check the isolation boundaries."],["Who can see my connector credentials?","They are encrypted at rest. Access depends on the connection and the deployment."],["Can I delete my data?","Yes. Contact us and we will delete your workspace. This removes its records and uploaded files from Triax systems. Copies in database backups expire on our provider's schedule, and AI model providers handle data under their own terms. Replies already sent stay with the people who received them."],["Is Triax available now?","It is in early access. Pricing and billing are not published yet."]];
export function Faq({subset=false}:{subset?:boolean}){const items=subset?[faq[7],faq[0],faq[3]]:faq;return <AccordionPrimitive.Root defaultValue={[items[0][0]]} className="m-faq">{items.map(([q,a])=><AccordionPrimitive.Item key={q} value={q}><AccordionPrimitive.Header><AccordionPrimitive.Trigger>{q}<span className="m-plus" aria-hidden="true"/></AccordionPrimitive.Trigger></AccordionPrimitive.Header><AccordionPrimitive.Panel><p>{a}</p></AccordionPrimitive.Panel></AccordionPrimitive.Item>)}</AccordionPrimitive.Root>}
export function ProductTabs(){const tabs=[["Review","Read the customer’s message, inspect the evidence, decide each issue."],["Knowledge","Upload .txt, .pdf and .docx files. See which sections each answer came from."],["Rules","Change the gate’s limits and blocked categories. A regression check runs before a change goes live."],["Usage","See token use per workspace."]]; return <Tabs defaultValue="Review" className="m-tabs"><TabsList variant="line" className="m-tabs-list">{tabs.map(([name])=><TabsTrigger key={name} value={name}>{name}</TabsTrigger>)}</TabsList><div className="m-tabs-panels">{tabs.map(([name,caption])=><TabsContent key={name} value={name} className="m-tab-panel"><Mockup type={name.toLowerCase()}/><p>{caption}</p></TabsContent>)}</div></Tabs>}
const replaySteps = [
  { label: "Customer message", title: "A question arrives", detail: "Alex asks about an order and a possible delivery change." },
  { label: "Context", title: "A source is available", detail: "The example includes shipping information for the order." },
  { label: "Review", title: "A person takes a look", detail: "The delivery change is held for review before any reply." },
  { label: "Complete", title: "Example complete", detail: "No message was sent. This walkthrough uses synthetic data." },
];
export function InteractiveTour() {
  const [step, setStep] = useState(0);
  return <div id="example" className="m-tour">
    <div className="m-window">
      <div className="m-window-bar m-replay-bar"><span>Review / Ticket 1042</span><span>{replaySteps[step].label}</span></div>
      <div className="m-window-body m-tour-grid">
        <div><div className="m-mock-label">Customer</div><p><span className="m-avatar">A</span> Alex Morgan</p><p>“Hi! Has my order shipped? Can I change the delivery date?”</p></div>
        <div><div className="m-mock-label">Suggested reply</div><p>Hi Alex, your order has shipped and is on its way. <u>[1]</u></p><p>I’ll check whether the delivery date can be changed and follow up with you.</p><p>Illustrative draft</p></div>
        <div><div className="m-mock-label">Evidence</div><p><u>[1]</u> Shipping information</p><p>Orders marked shipped have been handed to the carrier.</p><p><i className="m-dot held"/>Review needed</p><p>The delivery change needs a person’s attention.</p></div>
      </div>
      <div className="m-replay-controls"><div aria-live="polite"><p>{replaySteps[step].title}</p><p>{replaySteps[step].detail}</p></div><div className="m-stepper"><span>{step + 1} / {replaySteps.length}</span><button disabled={step === 0} onClick={() => setStep(step - 1)}>Previous</button><button onClick={() => setStep(step === replaySteps.length - 1 ? 0 : step + 1)}>{step === replaySteps.length - 1 ? "Replay" : step === 2 ? "Simulate approval" : "Next"}</button></div></div>
    </div><p className="m-sample">Sample data</p>
  </div>;
}
