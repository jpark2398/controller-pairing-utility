import { useEffect, useState } from "react";
import {
  PanelSection,
  PanelSectionRow,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { callable, definePlugin } from "@decky/api";
import { FaGamepad } from "react-icons/fa";

interface ControllerState {
  mac: string;
  label: string;
  connected: boolean;
}

interface GuardStatus {
  active: boolean;
  controllers: ControllerState[];
}

const getStatus = callable<[], GuardStatus>("get_status");
const setEnabled = callable<[enabled: boolean], boolean>("set_enabled");

function Content() {
  const [active, setActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [controllers, setControllers] = useState<ControllerState[]>([]);

  const refresh = async () => {
    try {
      const res = await getStatus();
      setActive(res.active);
      setControllers(res.controllers);
    } catch (err) {
      console.error("Failed to fetch guard status:", err);
    }
  };

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 2000);
    return () => clearInterval(timer);
  }, []);

  const onToggle = async (checked: boolean) => {
    setBusy(true);
    try {
      const nextState = await setEnabled(checked);
      setActive(nextState);
    } finally {
      setBusy(false);
      refresh();
    }
  };

  return (
    <PanelSection title="NS-Input Pairing Guard">
      <PanelSectionRow>
        <ToggleField
          label="Pairing Mode (Auto-Grab)"
          description={
            active
              ? "Scanning for SN30 Pros in sync mode — turn off once connected"
              : "Idle (no background Bluetooth scanning)"
          }
          checked={active}
          disabled={busy}
          onChange={onToggle}
        />
      </PanelSectionRow>
      {controllers.map((c) => (
        <PanelSectionRow key={c.mac}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              width: "100%",
              fontSize: "13px",
              opacity: c.connected ? 1 : 0.6,
            }}
          >
            <span>SN30 Pro {c.label}</span>
            <span>{c.connected ? "Connected" : "Offline"}</span>
          </div>
        </PanelSectionRow>
      ))}
    </PanelSection>
  );
}

export default definePlugin(() => ({
  name: "NS Controller Guard",
  titleView: <div className={staticClasses.Title}>NS Controller Guard</div>,
  content: <Content />,
  icon: <FaGamepad />,
}));
