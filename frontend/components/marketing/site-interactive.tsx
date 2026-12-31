"use client";
import { useEffect, useRef, useState } from "react";
import {
  AnimatePresence,
  motion,
  useInView,
  useReducedMotion,
} from "motion/react";
import { GradientFrame } from "./gradient-frame";
import { Accordion as AccordionPrimitive } from "@base-ui/react/accordion";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Mockup } from "./site";
const faq = [
  [
    "Does a person review every reply?",
    "You decide. Replies that pass the gate can send on their own. Anything uncertain, uncovered or in a blocked category is held. You can also start in shadow mode, where drafts are made but nothing is sent.",
  ],
  [
    "What happens when the knowledge base has no answer?",
    "The draft says what it could not answer, the issue is held for a person, and Triax does not fill the gap with a guess.",
  ],
  [
    "Where do answers come from?",
    "From the documents you upload and the tools you connect. Every draft lists the sources it used.",
  ],
  [
    "Which tools can I connect?",
    "Gmail, Slack, Shopify, Stripe, HubSpot, Ship24, and your own REST API or SQL database. Setup and approval requirements vary by provider.",
  ],
  [
    "How is my data kept apart from other customers?",
    "Every query is scoped to your workspace, and automated tests check the isolation boundaries.",
  ],
  [
    "Who can see my connector credentials?",
    "They are encrypted at rest. Access depends on the connection and the deployment.",
  ],
  [
    "Can I delete my data?",
    "Yes. Contact us and we will delete your workspace. This removes its records and uploaded files from Triax systems. Copies in database backups expire on our provider's schedule, and AI model providers handle data under their own terms. Replies already sent stay with the people who received them.",
  ],
  [
    "Is Triax available now?",
    "It is in early access. Pricing and billing are not published yet.",
  ],
];
export function Faq({ subset = false }: { subset?: boolean }) {
  const items = subset ? [faq[7], faq[0], faq[3]] : faq;
  return (
    <AccordionPrimitive.Root defaultValue={[items[0][0]]} className="m-faq">
      {items.map(([q, a]) => (
        <AccordionPrimitive.Item key={q} value={q}>
          <AccordionPrimitive.Header>
            <AccordionPrimitive.Trigger>
              {q}
              <span className="m-plus" aria-hidden="true" />
            </AccordionPrimitive.Trigger>
          </AccordionPrimitive.Header>
          <AccordionPrimitive.Panel>
            <p>{a}</p>
          </AccordionPrimitive.Panel>
        </AccordionPrimitive.Item>
      ))}
    </AccordionPrimitive.Root>
  );
}
export function ProductTabs() {
  const [active, setActive] = useState<string | number | null>("Review");
  const reduced = useReducedMotion();
  const tabs = [
    [
      "Review",
      "Read the customer’s message, inspect the evidence, decide each issue.",
    ],
    [
      "Knowledge",
      "Upload .txt, .pdf and .docx files. See which sections each answer came from.",
    ],
    [
      "Rules",
      "Change the gate’s limits and blocked categories. A regression check runs before a change goes live.",
    ],
    ["Usage", "See token use per workspace."],
  ];
  return (
    <Tabs value={active} onValueChange={setActive} className="m-tabs">
      <TabsList variant="line" className="m-tabs-list">
        {tabs.map(([name]) => (
          <TabsTrigger key={name} value={name}>
            {name}
            {active === name && (
              <motion.span
                layoutId={reduced ? undefined : "marketing-tab-indicator"}
                className="m-tab-indicator"
                transition={{ duration: 0.35, ease: "easeOut" }}
              />
            )}
          </TabsTrigger>
        ))}
      </TabsList>
      <div className="m-tabs-panels">
        {tabs.map(([name, caption]) => (
          <TabsContent key={name} value={name} className="m-tab-panel">
            <Mockup type={name.toLowerCase()} />
            <p>{caption}</p>
          </TabsContent>
        ))}
      </div>
    </Tabs>
  );
}

export function AnimatedScore({ value }: { value: number }) {
  const ref = useRef<HTMLElement>(null);
  const visible = useInView(ref, { once: true });
  const reduced = useReducedMotion();
  const [current, setCurrent] = useState(0);
  useEffect(() => {
    if (!visible || reduced) return;
    let start = 0;
    let frame = 0;
    const tick = (time: number) => {
      if (!start) start = time;
      const progress = Math.min((time - start) / 900, 1);
      setCurrent(value * progress);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [visible, value, reduced]);
  return <code ref={ref}>{(reduced ? value : current).toFixed(2)}</code>;
}
const tickets = [
  {
    id: "1042",
    name: "Alex Morgan",
    message: "Hi! Has my order shipped? Can I change the delivery date?",
    reply: "Hi Alex, your order has shipped and is on its way.",
    follow:
      "I’ll check whether the delivery date can be changed and follow up with you.",
    source: "Shipping information",
    evidence: "Orders marked shipped have been handed to the carrier.",
    note: "The delivery change needs a person’s attention.",
  },
  {
    id: "1043",
    name: "Jordan Lee",
    message: "Can I return my order if it does not fit?",
    reply:
      "Hi Jordan, eligible items can be returned within the return window.",
    follow: "A person can help you start the return.",
    source: "Return policy",
    evidence: "The return policy explains eligibility and the return window.",
    note: "A person will confirm the order details.",
  },
  {
    id: "1044",
    name: "Sam Rivera",
    message: "Where can I find my invoice?",
    reply: "Hi Sam, your invoice is available in your account.",
    follow: "Open your order history to find the invoice.",
    source: "Billing help",
    evidence: "Invoices are available from the order history page.",
    note: "Account-specific questions can be reviewed.",
  },
  {
    id: "1045",
    name: "Taylor Kim",
    message: "How do I update my shipping address?",
    reply: "Hi Taylor, address changes depend on the order’s status.",
    follow: "A person will check if your order can still be updated.",
    source: "Order changes",
    evidence: "Changes are subject to the order’s fulfillment status.",
    note: "The address change needs a person’s attention.",
  },
];
export function InteractiveTour() {
  const [step, setStep] = useState(0);
  const [paused, setPaused] = useState(false);
  const reduced = useReducedMotion();
  useEffect(() => {
    if (paused || reduced) return;
    const timer = window.setInterval(
      () => setStep((s) => (s + 1) % tickets.length),
      9000,
    );
    return () => window.clearInterval(timer);
  }, [paused, reduced]);
  const ticket = tickets[step];
  function change(delta: number) {
    setPaused(true);
    setStep((s) => (s + delta + tickets.length) % tickets.length);
  }
  return (
    <div
      id="example"
      className="m-tour"
      onPointerDown={() => setPaused(true)}
      onFocusCapture={() => setPaused(true)}
    >
      <GradientFrame>
        <div className="m-window">
          <div className="m-window-bar m-replay-bar">
            <span>Review / Ticket {ticket.id}</span>
            <span>Customer message</span>
          </div>
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={ticket.id}
              className="m-window-body m-tour-grid"
              initial={reduced ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.3 }}
            >
              <div>
                <div className="m-mock-label">Customer</div>
                <p>
                  <span className="m-avatar">{ticket.name[0]}</span>{" "}
                  {ticket.name}
                </p>
                <p>“{ticket.message}”</p>
              </div>
              <div>
                <div className="m-mock-label">Suggested reply</div>
                <p>
                  {ticket.reply} <u>[1]</u>
                </p>
                <p>{ticket.follow}</p>
                <p>Illustrative draft</p>
              </div>
              <div>
                <div className="m-mock-label">Evidence</div>
                {[
                  <>
                    <u>[1]</u> {ticket.source}
                  </>,
                  ticket.evidence,
                  <>
                    <i className="m-dot held" />
                    Review needed
                  </>,
                  ticket.note,
                ].map((row, i) => (
                  <motion.p
                    key={i}
                    initial={reduced ? false : { opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: i * 0.08, duration: 0.35 }}
                  >
                    {row}
                  </motion.p>
                ))}
              </div>
            </motion.div>
          </AnimatePresence>
          <div className="m-replay-controls">
            <div>
              <p>Evidence, made visible</p>
              <p>Each example uses sample data. No message is sent.</p>
            </div>
            <div className="m-stepper" aria-label="Sample tickets">
              <span aria-live="polite">
                {step + 1} / {tickets.length}
              </span>
              <button onClick={() => change(-1)}>Previous</button>
              <button onClick={() => change(1)}>Next</button>
            </div>
          </div>
        </div>
      </GradientFrame>
      <p className="m-sample">Sample data</p>
    </div>
  );
}
