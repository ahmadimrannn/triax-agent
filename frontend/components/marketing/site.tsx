import Link from "next/link";
import Image from "next/image";
import {
  InteractiveTour,
  ProductTabs,
  Faq,
  AnimatedScore,
} from "./site-interactive";
import { Reveal } from "./reveal";
import { ShaderBackgrounds, ShaderProvider } from "./shader-backgrounds";
import { GradientFrame } from "./gradient-frame";
import { Statement } from "./statement";
import {
  Braces,
  Database,
  ShieldCheck,
  LockKeyhole,
  UserCheck,
  Waypoints,
} from "lucide-react";
export const connections = [
  ["Gmail", "Receive support email and send threaded replies.", "Channel"],
  ["Slack", "Review and approve replies from a channel.", "Channel"],
  ["Shopify", "Look up orders for the customer who wrote in.", "Commerce"],
  ["Stripe", "Check payment status for the same customer.", "Billing"],
  ["HubSpot", "Bring in CRM context.", "CRM"],
  ["Ship24", "Shipment tracking.", "Tracking"],
  ["REST", "Read from your own API.", "Custom"],
  ["SQL", "Read from your own database.", "Custom"],
];
export const reasons = [
  [
    "has_uncovered_aspects",
    "The draft says part of the question is unanswered.",
  ],
  [
    "cites_unretrieved_chunk",
    "The draft cites a source that was never retrieved.",
  ],
  ["grounding_not_grounded", "The evidence is partial or missing."],
  ["category_blocked", "The category is on your list, such as billing."],
  [
    "distance_over_limit",
    "The best match is farther than your similarity limit.",
  ],
  ["draft_hash_mismatch", "The text changed after it was reviewed."],
];
export function Logo({ name }: { name: string }) {
  return (
    <span className="m-provider">
      {["Gmail", "Slack", "Shopify", "Stripe", "HubSpot"].includes(name) ? (
        <Image
          className="m-logo"
          src={`/brands/${name.toLowerCase()}.svg`}
          width={32}
          height={32}
          alt=""
        />
      ) : name === "Ship24" ? (
        <span className="m-ship24-mark" aria-hidden="true">
          S24
        </span>
      ) : name === "REST" ? (
        <Braces aria-hidden="true" />
      ) : (
        <Database aria-hidden="true" />
      )}
      <span>{name}</span>
    </span>
  );
}

export function Section({
  children,
  id,
  className = "",
}: {
  children: React.ReactNode;
  id?: string;
  className?: string;
}) {
  return (
    <section id={id} className={`m-container m-section ${className}`}>
      <Reveal>{children}</Reveal>
    </section>
  );
}
export function Button({
  children,
  outline = false,
}: {
  children: React.ReactNode;
  outline?: boolean;
}) {
  return (
    <Link href="/sign-up" className={`m-button ${outline ? "m-outline" : ""}`}>
      {children}
    </Link>
  );
}
export function AppWindow({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <GradientFrame>
        <div
          className={`m-window m-window-${title.toLowerCase().replaceAll(" ", "-")}`}
          aria-hidden="true"
        >
          <div className="m-window-bar">
            <span className="m-window-dots">
              <i />
              <i />
              <i />
            </span>
            {title}
          </div>
          <div className="m-window-body">{children}</div>
        </div>
      </GradientFrame>
      <p className="m-sample">Sample data</p>
    </div>
  );
}

export function Mockup({ type = "review" }: { type?: string }) {
  return (
    <AppWindow
      title={
        type === "review"
          ? "Review / Ticket 1042"
          : type.charAt(0).toUpperCase() + type.slice(1)
      }
    >
      {type === "knowledge" || type === "evidence" ? (
        <>
          <div className="m-mock-label">
            Sources <span>Distance</span>
          </div>
          <div className="m-mock-row">
            Shipping information <AnimatedScore value={0.31} />
          </div>
          <div className="m-mock-row">
            Order changes <AnimatedScore value={0.44} />
          </div>
          <div className="m-mock-row">
            Similarity limit <AnimatedScore value={0.5} />
          </div>
        </>
      ) : type === "rules" || type === "gate" ? (
        <>
          <div className="m-mock-row">
            <code>grounding</code>
            <span>
              <i className="m-dot sent" />
              Grounded
            </span>
          </div>
          <div className="m-mock-row">
            <code>citations</code>
            <span>
              <i className="m-dot sent" />
              Verified
            </span>
          </div>
          <div className="m-mock-row">
            <code>uncovered_aspects</code>
            <span>
              <i className="m-dot held" />
              Held
            </span>
          </div>
        </>
      ) : type === "usage" ? (
        <>
          <div className="m-mock-label">Workspace usage</div>
          <div className="m-mock-row">
            Input tokens <code>12,480</code>
          </div>
          <div className="m-mock-row">
            Output tokens <code>3,210</code>
          </div>
        </>
      ) : type === "draft" ? (
        <>
          <div className="m-mock-label">Suggested reply</div>
          <p className="m-draft-copy">
            Your order has shipped. <u>[1]</u> Delivery changes depend on the
            carrier. <u>[2]</u>
          </p>
          <div className="m-mock-row">
            [1] Shipping information <AnimatedScore value={0.31} />
          </div>
          <div className="m-mock-row">
            [2] Order changes <AnimatedScore value={0.44} />
          </div>
        </>
      ) : type === "split" ? (
        <>
          <div className="m-mock-label">Customer message</div>
          <p>I have a billing question and a webhook error.</p>
          <div className="m-mock-row">
            Billing question <span>Issue 1</span>
          </div>
          <div className="m-mock-row">
            Webhook error <span>Issue 2</span>
          </div>
        </>
      ) : (
        <>
          <div className="m-mock-label">
            Alex Morgan <span>Ticket 1042</span>
          </div>
          <p>Hi! Has my order shipped? Can I change the delivery date?</p>
          <div className="m-mock-row">
            Order shipped?{" "}
            <span>{type === "decision" ? "Approve" : "Grounded [1]"}</span>
          </div>
          <div className="m-mock-row">
            Change delivery date{" "}
            <span>
              {type === "decision" ? "Reject" : "Held · Uncovered aspects"}
            </span>
          </div>
          {type === "decision" && (
            <>
              <div className="m-mock-label">Final reply</div>
              <p>
                Your order has shipped. A person will follow up about changing
                the delivery date.
              </p>
            </>
          )}
        </>
      )}
    </AppWindow>
  );
}
export function Connections() {
  return (
    <div className="m-connections">
      {connections.map(([name, description, category]) => (
        <div className="m-connection" key={name}>
          <Logo name={name} />
          <h3>{name}</h3>
          <p>{description}</p>
          <small>
            {category}
            {name === "Ship24" ? " · In verification" : ""}
          </small>
        </div>
      ))}
    </div>
  );
}
export function GateTable() {
  return (
    <div className="m-table">
      {reasons.map(([key, value]) => (
        <div key={key}>
          <code>{key}</code>
          <p>{value}</p>
        </div>
      ))}
    </div>
  );
}
export function CTA({ shader = false }: { shader?: boolean }) {
  return (
    <section className="m-container m-cta">
      <div className={`m-cta-inner ${shader ? "m-silk-fallback" : ""}`}>
        {shader && (
          <div className="m-silk-layer" data-shader="cta" aria-hidden="true" />
        )}
        <h2>Give every reply a source.</h2>
        <Button>Get started</Button>
      </div>
    </section>
  );
}
const steps = [
  [
    "Split the ticket",
    "A ticket with a billing question and a webhook error becomes two issues, each with its own search and its own draft.",
    "split",
  ],
  [
    "Find the evidence",
    "Each issue searches your knowledge base. Facts about the customer from connected tools are fetched when the ticket arrives.",
    "evidence",
  ],
  [
    "Draft with citations",
    "The draft cites the chunks it used. A citation that points to something Triax never retrieved is rejected.",
    "draft",
  ],
  [
    "Check before sending",
    "A rule engine written as code, not a prompt, decides whether a reply may send. Everything else waits for a person.",
    "gate",
  ],
];
export function Home() {
  return (
    <ShaderProvider>
      <ShaderBackgrounds />
      <section className="m-hero">
        <div
          className="m-hero-backdrop"
          data-shader="hero"
          aria-hidden="true"
        />
        <div className="m-container m-hero-content">
          <h1>AI support, backed by your knowledge.</h1>
          <p>
            Triax drafts each reply from your knowledge base and customer data,
            cites every source, and holds anything uncertain for a person to
            review.
          </p>
          <div className="m-hero-buttons">
            <Button>Get started</Button>
            <Link className="m-button m-outline" href="#how-it-works">
              See how it works
            </Link>
          </div>
          <small>Early access. Works with Gmail and Slack.</small>
          <InteractiveTour />
        </div>
      </section>
      <Section className="m-works">
        <p>Works with</p>
        <div className="m-marquee">
          <div className="m-marquee-track">
            {[0, 1].map((copy) => (
              <div
                className="m-marquee-group"
                aria-hidden={copy === 1}
                key={copy}
              >
                {connections.map(([name]) => (
                  <Logo key={name} name={name} />
                ))}
              </div>
            ))}
          </div>
        </div>
        <small>Setup and availability vary by provider.</small>
      </Section>
      <Statement />
      <Section className="m-inverse m-gate">
        <h2>Code decides what is allowed to send.</h2>
        <p>
          These are the reasons a reply is held. Each one is a plain check in
          code.
        </p>
        <GateTable />
        <Link className="m-text-link" href="/security">
          Read the security details
        </Link>
      </Section>
      <Section id="how-it-works">
        <div className="m-section-label">How it works</div>
        <div className="m-steps">
          {steps.map(([title, body, type], i) => (
            <div className="m-split" key={title}>
              <div>
                <span className="m-number">0{i + 1}</span>
                <h2>{title}</h2>
                <p>{body}</p>
              </div>
              <Mockup type={type} />
            </div>
          ))}
        </div>
      </Section>
      <Section>
        <h2>One place to review, teach and tune.</h2>
        <ProductTabs />
      </Section>
      <Section>
        <div className="m-split">
          <div>
            <h2>One ticket. Two issues. Two decisions.</h2>
            <p>
              Approve one issue and reject another. Triax builds one reply from
              the approved parts and a fixed line for the rest. Nothing sends
              until every issue has a decision.
            </p>
          </div>
          <Mockup type="decision" />
        </div>
      </Section>
      <Section>
        <h2>Connect the tools your answers depend on.</h2>
        <Connections />
      </Section>
      <Section>
        <h2>Built so one customer’s data stays theirs.</h2>
        <div className="m-feature-grid">
          {[
            [
              "Tenant isolation",
              "Data is scoped to a workspace, and automated tests exercise the isolation boundaries.",
            ],
            [
              "Send gate",
              "Only one code path is allowed to send, and a test enforces it.",
            ],
            [
              "Single-use approvals",
              "Each approval is claimed once, so two reviewers cannot both send.",
            ],
            [
              "Encrypted credentials",
              "Connector credentials are encrypted at rest.",
            ],
          ].map(([a, b], i) => {
            const Icon = [ShieldCheck, Waypoints, UserCheck, LockKeyhole][i];
            return (
              <div key={a}>
                <Icon aria-hidden="true" />
                <h3>{a}</h3>
                <p>{b}</p>
              </div>
            );
          })}
        </div>
        <Link className="m-text-link" href="/security">
          See all security details
        </Link>
      </Section>
      <Section>
        <div className="m-split">
          <h2>In early access.</h2>
          <div>
            <p>
              Pricing and billing are not published yet. Create a workspace and
              try the review flow.
            </p>
            <Button>Get started</Button>
          </div>
        </div>
      </Section>
      <Section>
        <h2>Frequently asked questions.</h2>
        <Faq />
      </Section>
      <CTA />
    </ShaderProvider>
  );
}
export function PageHero({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <ShaderProvider>
      <ShaderBackgrounds />
      <section className="m-page-hero">
        <div
          className="m-hero-backdrop m-page-hero-backdrop"
          data-shader="hero"
          aria-hidden="true"
        />
        <div className="m-container m-page-hero-content">
          <h1>{title}</h1>
          <p>{description}</p>
        </div>
      </section>
    </ShaderProvider>
  );
}
export function Product() {
  return (
    <>
      <PageHero
        title="One ticket, split into issues, each with its own evidence."
        description="From the first customer message to the final decision, every step is visible to your team."
      />
      <Section>
        {[
          [
            "Understand each issue",
            "Triax splits a customer’s ticket into individual issues. Each issue gets its own search and draft.",
            "review",
          ],
          [
            "See the supporting material",
            "Review the retrieved knowledge and customer context behind each answer. Citations show which sources the draft used.",
            "evidence",
          ],
          [
            "Keep people in control",
            "The send gate holds uncertain replies for review. Decide each issue before a final reply is sent.",
            "decision",
          ],
          [
            "Adapt and evaluate",
            "Set the gate’s limits and blocked categories for your workspace. A regression check runs before a change goes live.",
            "rules",
          ],
        ].map(([a, b, c]) => (
          <div className="m-split m-product-row" key={a}>
            <div>
              <h2>{a}</h2>
              <p>{b}</p>
            </div>
            <Mockup type={c} />
          </div>
        ))}
      </Section>
      <Section>
        <h2>What Triax does not do</h2>
        <div className="m-plain-list">
          <p>It does not send a reply the gate has not allowed.</p>
          <p>It does not guess when your knowledge base is silent.</p>
          <p>It does not reuse an approval. Each one is single-use.</p>
        </div>
      </Section>
      <CTA />
    </>
  );
}
export function Integrations() {
  return (
    <>
      <PageHero
        title="Better answers start with better context."
        description="Bring your support channels and customer data together. Setup, permissions and availability vary by provider."
      />
      <Section>
        <Connections />
      </Section>
      <Section>
        <h2>How a connection works</h2>
        <div className="m-three">
          {[
            [
              "Connect",
              "Authorize with OAuth or add credentials. They are encrypted at rest.",
            ],
            ["Scope", "Each connection belongs to one workspace."],
            ["Use", "Triax fetches what a ticket needs when it arrives."],
          ].map(([a, b]) => (
            <div key={a}>
              <h3>{a}</h3>
              <p>{b}</p>
            </div>
          ))}
        </div>
        <p>
          Some connections require provider approval or extra configuration.
          Ship24 live verification is pending.
        </p>
      </Section>
      <CTA />
    </>
  );
}
export function Security() {
  return (
    <>
      <PageHero
        title="Security and isolation."
        description="How Triax protects customer data and prevents unverified replies."
      />
      <Section>
        <GradientFrame>
          <div className="m-spec">
            {[
              [
                "Tenant isolation",
                "Workspace data is scoped to a tenant. Automated tests exercise the isolation boundaries.",
              ],
              [
                "Deterministic send gate",
                "Code checks your rules and the evidence before a reply is eligible to send. Uncertain cases are held for a person.",
              ],
              [
                "Single-use approvals",
                "Review decisions use database transitions and delivery claims. Unconfirmed outcomes need operator review.",
              ],
              [
                "Encrypted credentials",
                "Connector credentials are encrypted at rest. Access and provider permissions depend on the connection and deployment.",
              ],
              [
                "Protected routes",
                "Every API route requires authentication, and a test walks all routes and fails if one is left open.",
              ],
              [
                "Signed requests",
                "Requests from the dashboard to the API are signed, short-lived and protected against replay.",
              ],
              [
                "Data deletion",
                "On request, we delete a workspace. Its records and uploaded files are removed from our systems. Backups expire on the provider's schedule.",
              ],
            ].map(([a, b]) => (
              <div key={a}>
                <h3>{a}</h3>
                <p>{b}</p>
              </div>
            ))}
          </div>
        </GradientFrame>
      </Section>
      <Section>
        <h2>Why a reply is held</h2>
        <GateTable />
        <p>
          Triax is in early access and has not been through a third-party audit.
        </p>
      </Section>
      <CTA />
    </>
  );
}
export function Pricing() {
  return (
    <>
      <PageHero
        title="Start with the right support workflow."
        description="Triax is in early access. Pricing and subscription billing are not published yet."
      />
      <Section>
        <GradientFrame>
          <div className="m-pricing">
            <div>
              <h3>A workspace for review-first support.</h3>
              <p>Create an account to explore the available features.</p>
              <Button>Get started</Button>
            </div>
            <div className="m-plain-list">
              {[
                "Review queue with issue-level decisions",
                "Knowledge sources and citations",
                "Channel and data connections",
                "Rules and evaluation tools",
              ].map((x) => (
                <p key={x}>{x}</p>
              ))}
            </div>
          </div>
        </GradientFrame>
      </Section>
      <Section>
        <h2>Frequently asked questions.</h2>
        <Faq subset />
      </Section>
      <CTA />
    </>
  );
}
