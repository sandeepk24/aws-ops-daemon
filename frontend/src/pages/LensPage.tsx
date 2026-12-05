import type { LensKey } from "../types/api";

interface LensPageProps {
  lens: LensKey;
  title: string;
  description: string;
}

export function LensPage({ lens, title, description }: LensPageProps): JSX.Element {
  return (
    <section>
      <h2>{title}</h2>
      <p>{description}</p>
      <div className="empty-card">
        <strong>Scaffold status</strong>
        <p>
          The <code>{lens}</code> lens is wired to typed routes and frontend navigation,
          but all collector, analytics, and recommendation behavior is still stubbed.
        </p>
      </div>
    </section>
  );
}
