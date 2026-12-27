import styles from "./DemoBanner.module.css";

const REPO_URL = "https://github.com/Alema-em/vigil";

export function DemoBanner() {
  return (
    <p className={styles.banner}>
      Recorded replay of the simulator. The full stack runs with make up.{" "}
      <a className={styles.link} href={REPO_URL}>
        Repo
      </a>
    </p>
  );
}
