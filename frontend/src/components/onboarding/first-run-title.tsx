import styles from "./first-run.module.css";

/** The one question a step asks, and at most a sentence under it. */
export function StepTitle({ title, hint }: { title: string; hint?: string }) {
  return (
    <header className={styles.title}>
      <h2>{title}</h2>
      {hint && <p>{hint}</p>}
    </header>
  );
}
