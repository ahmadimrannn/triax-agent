import type { ReactNode } from "react";
import { legalConfig } from "@/lib/legal-config";
import { LegalToc, type LegalSection } from "./legal-toc";
type Entry = LegalSection & { body: ReactNode };
const contact = legalConfig.contactEmail ? (
  <a href={`mailto:${legalConfig.contactEmail}`}>{legalConfig.contactEmail}</a>
) : (
  "Contact details are available inside your workspace."
);
const privacy: Entry[] = [
  {
    id: "who-we-are",
    number: 1,
    title: "Who we are",
    body: (
      <p>
        {legalConfig.operatorName} provides an early access service for
        businesses to draft customer support replies in workspaces, cite sources
        and hold uncertain replies for review.
      </p>
    ),
  },
  {
    id: "what-we-collect",
    number: 2,
    title: "What we collect",
    body: (
      <>
        <p>
          Account data includes your email, name if given, and sign-in details
          handled by the authentication provider.
        </p>
        <p>
          Workspace content includes uploaded .txt, .pdf and .docx documents,
          document chunks and embeddings, tickets and customer messages, drafts,
          issue decisions, sent replies and send logs, settings and rules, usage
          logs with token counts, and operational traces.
        </p>
      </>
    ),
  },
  {
    id: "how-we-use-it",
    number: 3,
    title: "How we use it",
    body: (
      <p>
        We use data to operate workspaces, retrieve relevant knowledge and
        customer context, draft and review replies, send replies as configured,
        and record usage and operational traces.
      </p>
    ),
  },
  {
    id: "roles",
    number: 4,
    title: "Roles",
    body: (
      <p>
        For account data, {legalConfig.operatorName} decides how the data is
        used. For workspace content, the business that owns the workspace
        decides what goes in, and {legalConfig.operatorName} processes it to
        provide the service.
      </p>
    ),
  },
  {
    id: "ai-providers",
    number: 5,
    title: "AI model providers",
    body: (
      <p>
        Ticket text, relevant knowledge chunks and allowlisted customer fields
        are sent to Google Gemini to create drafts. Document text is sent to
        Google Gemini to create embeddings.
      </p>
    ),
  },
  {
    id: "service-providers",
    number: 6,
    title: "Service providers",
    body: (
      <>
        <p>
          We use the following services to provide the product. Hosting is
          provided by our hosting provider.
        </p>
        <div className="legal-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Purpose</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Google Gemini</td>
                <td>Drafts and embeddings</td>
              </tr>
              <tr>
                <td>Neon Auth</td>
                <td>Authentication</td>
              </tr>
              <tr>
                <td>PostgreSQL database provider</td>
                <td>Workspace data and embeddings</td>
              </tr>
              <tr>
                <td>Cloudflare R2</td>
                <td>Document storage</td>
              </tr>
              <tr>
                <td>Langfuse</td>
                <td>Operational tracing</td>
              </tr>
              <tr>
                <td>Our hosting provider</td>
                <td>Hosting the service</td>
              </tr>
            </tbody>
          </table>
        </div>
      </>
    ),
  },
  {
    id: "google-user-data",
    number: 7,
    title: "Google user data",
    body: (
      <>
        <p>
          The Gmail connection uses gmail.readonly to receive support email and
          gmail.send to send replies. It accesses message content and related
          email information to provide these features in the product interface.
          Google user data is used only to provide those features and is not
          used for advertising.
        </p>
        <p>
          “{legalConfig.operatorName}’s use and transfer of information received
          from Google APIs will adhere to the{" "}
          <a href="https://developers.google.com/terms/api-services-user-data-policy">
            Google API Services User Data Policy
          </a>
          , including Limited Use requirements.”
        </p>
      </>
    ),
  },
  {
    id: "connected-tools",
    number: 8,
    title: "Other connected tools",
    body: (
      <p>
        Slack reads messages in channels it is added to and posts replies and
        review messages. Shopify, Stripe, HubSpot, Ship24, REST APIs and SQL
        databases can provide customer facts needed for a ticket. These facts
        are fetched when a ticket arrives rather than synced in bulk, and only
        allowlisted fields are passed to the model.
      </p>
    ),
  },
  {
    id: "cookies-and-storage",
    number: 9,
    title: "Cookies and storage",
    body: (
      <p>
        Authentication uses session cookies. The interface stores your theme
        preference in browser local storage. We do not use analytics or
        advertising tracking scripts in the application code.
      </p>
    ),
  },
  {
    id: "security",
    number: 10,
    title: "Security",
    body: (
      <p>
        Workspace data is scoped to a workspace, and automated tests check the
        boundaries between workspaces. Connector credentials are encrypted at
        rest.
      </p>
    ),
  },
  {
    id: "retention-and-deletion",
    number: 11,
    title: "Retention and deletion",
    body: (
      <p>
        Contact us to request deletion of your workspace. We remove its records
        and uploaded files from Triax systems. Copies in database backups expire
        on our provider&apos;s schedule. AI model providers handle data under
        their own terms, and copies in connected customer systems and replies
        already sent remain there. Older traces may not be linked to a workspace
        and may remain. {contact}
      </p>
    ),
  },
  {
    id: "your-rights",
    number: 12,
    title: "Your rights",
    body: (
      <p>
        Depending on applicable law, you may request access, correction,
        deletion, objection or portability of your data. To make a request:{" "}
        {contact}
      </p>
    ),
  },
  {
    id: "international-processing",
    number: 13,
    title: "International processing",
    body: <p>Our providers may process data outside your country.</p>,
  },
  {
    id: "changes",
    number: 14,
    title: "Changes to this policy",
    body: <p>We may update this policy as the service changes.</p>,
  },
  {
    id: "contact",
    number: 15,
    title: "Contact",
    body: (
      <>
        <p>{contact}</p>
        <p>Triax is a business product and is not directed to children.</p>
      </>
    ),
  },
];
const terms: Entry[] = [
  {
    id: "acceptance",
    number: 1,
    title: "Acceptance",
    body: <p>By using {legalConfig.operatorName}, you agree to these terms.</p>,
  },
  {
    id: "early-access",
    number: 2,
    title: "Early access",
    body: (
      <p>
        Triax is in early access. Features may change, the service is provided
        as is, and we make no uptime commitment. Billing is not set up. We will
        give notice before any charges begin.
      </p>
    ),
  },
  {
    id: "accounts",
    number: 3,
    title: "Accounts",
    body: (
      <p>
        You are responsible for your account and for how your workspace is used.
      </p>
    ),
  },
  {
    id: "acceptable-use",
    number: 4,
    title: "Acceptable use",
    body: (
      <p>
        Use the service lawfully and do not interfere with the service or other
        workspaces.
      </p>
    ),
  },
  {
    id: "your-content",
    number: 5,
    title: "Your content and customer data",
    body: (
      <p>
        You own your content and customer data. You give{" "}
        {legalConfig.operatorName} permission to process them to run the
        service. You confirm that you have the rights and any required consent
        to process your customers’ data and connect your tools.
      </p>
    ),
  },
  {
    id: "ai-drafts",
    number: 6,
    title: "AI drafts",
    body: (
      <p>
        Drafts can be wrong or incomplete. The send gate reduces risk but cannot
        remove it. You are responsible for the rules you set, what is sent from
        your workspace, and review as configured.
      </p>
    ),
  },
  {
    id: "third-party-services",
    number: 7,
    title: "Third-party services",
    body: <p>Connected services are governed by their own terms.</p>,
  },
  {
    id: "intellectual-property",
    number: 8,
    title: "Intellectual property",
    body: (
      <p>
        {legalConfig.operatorName} retains its rights in the service. You retain
        your rights in your content.
      </p>
    ),
  },
  {
    id: "suspension-and-termination",
    number: 9,
    title: "Suspension and termination",
    body: (
      <p>
        We may suspend or terminate access to the service. Contact us to request
        workspace deletion; we remove its records and uploaded files from Triax
        systems. Database backups expire on the provider&apos;s schedule. AI
        model providers handle data under their own terms, and copies in
        connected customer systems and replies already sent remain there. Older
        traces may remain. {contact}
      </p>
    ),
  },
  {
    id: "disclaimers",
    number: 10,
    title: "Disclaimers",
    body: (
      <p>
        To the extent permitted by law, the service is provided as is, without
        warranties.
      </p>
    ),
  },
  {
    id: "limitation-of-liability",
    number: 11,
    title: "Limitation of liability",
    body: (
      <p>
        To the extent allowed by law, {legalConfig.operatorName} is not liable
        for indirect or consequential losses arising from use of the service.
      </p>
    ),
  },
  ...(legalConfig.governingLaw
    ? [
        {
          id: "governing-law",
          number: 12,
          title: "Governing law",
          body: <p>These terms are governed by {legalConfig.governingLaw}.</p>,
        },
      ]
    : []),
  {
    id: "changes",
    number: 13,
    title: "Changes",
    body: <p>We may update these terms as the service changes.</p>,
  },
  { id: "contact", number: 14, title: "Contact", body: <p>{contact}</p> },
];
export function LegalPage({ kind }: { kind: "privacy" | "terms" }) {
  const entries = kind === "privacy" ? privacy : terms;
  return (
    <div className="m-container legal-page">
      <header className="legal-header">
        <h1>{kind === "privacy" ? "Privacy Policy" : "Terms of Service"}</h1>
        <p>Last updated: {legalConfig.lastUpdated}</p>
      </header>
      <div className="legal-layout">
        <LegalToc
          sections={entries.map(({ id, title, number }) => ({
            id,
            title,
            number,
          }))}
        />
        <article className="legal-content">
          {entries.map((entry) => (
            <section id={entry.id} key={entry.id}>
              <h2>
                {entry.number}. {entry.title}
              </h2>
              {entry.body}
            </section>
          ))}
        </article>
      </div>
    </div>
  );
}
