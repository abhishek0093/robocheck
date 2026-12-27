import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "./tokens.css";
import "./app.css";
import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, onSignedOut } from "./api";
import { GlyphSprite } from "./Glyph";
import { Review } from "./Review";
import { SignIn } from "./SignIn";

function App() {
  const [demo, setDemo] = useState<number | null>(null); // the demo's number of label mistakes; null: not the demo
  const [user, setUser] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    onSignedOut(() => setUser(null));
    api.me().then((me) => { setDemo(me.demo); setUser(me.username); }).catch(() => setUser(null));
  }, []);

  return (
    <>
      <GlyphSprite />
      <div className="narrow-notice" role="alert">Widen this window to at least 1280 px to review</div>
      {user === undefined ? null : user === null ? (
        <SignIn onSignedIn={setUser} />
      ) : (
        <Review user={user} demo={demo} onSignOut={() => api.logout().finally(() => setUser(null))} />
      )}
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
