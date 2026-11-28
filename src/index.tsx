import { ChangeEvent, useEffect, useRef, useState } from "react";
import {
  ButtonItem,
  ConfirmModal,
  Focusable,
  PanelSection,
  PanelSectionRow,
  TextField,
  ToggleField,
  showModal,
  staticClasses,
} from "@decky/ui";
import { callable, definePlugin } from "@decky/api";
import { FaGamepad, FaPlus, FaStar } from "react-icons/fa";

interface SavedController {
  mac: string;
  alias: string;
  remove_on_disconnect: boolean;
  favorite: boolean;
  connected: boolean;
}

interface UnsavedController {
  mac: string;
  name: string;
  suggested_remove: boolean;
}

interface GuardStatus {
  active: boolean;
  open_seconds: number;
  saved: SavedController[];
  unsaved: UnsavedController[];
}

const getStatus = callable<[], GuardStatus>("get_status");
const setEnabled = callable<[enabled: boolean], boolean>("set_enabled");
const setOpenPairing = callable<[seconds: number], number>("set_open_pairing");
const saveController = callable<
  [mac: string, alias: string, remove_on_disconnect: boolean, favorite: boolean],
  boolean
>("save_controller");
const toggleFavorite = callable<[mac: string], boolean>("toggle_favorite");
const deleteController = callable<[mac: string], boolean>("delete_controller");

interface EditModalProps {
  mac: string;
  initialAlias: string;
  initialRemove: boolean;
  initialFavorite: boolean;
  isExisting: boolean;
  onSaved: () => void;
  closeModal?: () => void;
}

function EditControllerModal({
  mac,
  initialAlias,
  initialRemove,
  initialFavorite,
  isExisting,
  onSaved,
  closeModal,
}: EditModalProps) {
  const [alias, setAlias] = useState(initialAlias);
  const [removeOnDisconnect, setRemoveOnDisconnect] = useState(initialRemove);
  const [favorite, setFavorite] = useState(initialFavorite);

  const handleSave = async () => {
    await saveController(mac, alias, removeOnDisconnect, favorite);
    onSaved();
    closeModal?.();
  };

  const handleDelete = async () => {
    await deleteController(mac);
    onSaved();
    closeModal?.();
  };

  return (
    <ConfirmModal
      strTitle={isExisting ? "Edit Controller" : "Add Controller"}
      strOKButtonText="Save"
      strCancelButtonText="Cancel"
      onOK={handleSave}
      onCancel={() => closeModal?.()}
      closeModal={closeModal}
    >
      <div style={{ fontSize: "12px", opacity: 0.7, marginBottom: "8px" }}>
        MAC: {mac}
      </div>
      <TextField
        label="Display Alias"
        value={alias}
        onChange={(e: ChangeEvent<HTMLInputElement>) => setAlias(e.target.value)}
      />
      <div style={{ marginTop: "8px" }}>
        <ToggleField
          label="Favorite (pin to top)"
          checked={favorite}
          onChange={setFavorite}
        />
      </div>
      <div style={{ marginTop: "4px" }}>
        <ToggleField
          label="Forget on disconnect"
          description="Enable for Switch / NS-Input controllers; disable for X-Input, D-Input, DualSense, or Xbox"
          checked={removeOnDisconnect}
          onChange={setRemoveOnDisconnect}
        />
      </div>
      {isExisting && (
        <div style={{ marginTop: "12px" }}>
          <ButtonItem layout="below" onClick={handleDelete}>
            Remove Saved Controller
          </ButtonItem>
        </div>
      )}
    </ConfirmModal>
  );
}

interface ControllerRowProps {
  label: string;
  status: string;
  statusColor?: string;
  dimmed?: boolean;
  isFavorite?: boolean;
  isUnsaved?: boolean;
  onSelect: () => void;
  onToggleFavorite?: () => void;
}

function ControllerRow({
  label,
  status,
  statusColor,
  dimmed,
  isFavorite,
  isUnsaved,
  onSelect,
  onToggleFavorite,
}: ControllerRowProps) {
  const [focused, setFocused] = useState(false);
  const rowRef = useRef<HTMLDivElement>(null);
  const lastTriggerRef = useRef(0);

  const handleSelect = () => {
    const now = Date.now();
    if (now - lastTriggerRef.current < 250) {
      return;
    }
    lastTriggerRef.current = now;
    onSelect();
  };

  return (
    <Focusable
      onActivate={handleSelect}
      onClick={handleSelect}
      onGamepadFocus={() => {
        setFocused(true);
        rowRef.current?.scrollIntoView({ block: "nearest" });
      }}
      onGamepadBlur={() => setFocused(false)}
      onOKActionDescription={isUnsaved ? "Add" : "Edit"}
      onSecondaryActionDescription={
        !isUnsaved && onToggleFavorite
          ? isFavorite
            ? "Unfavorite"
            : "Favorite"
          : undefined
      }
      onSecondaryButton={!isUnsaved && onToggleFavorite ? onToggleFavorite : undefined}
      style={{
        padding: "6px 8px",
        borderRadius: "4px",
        cursor: "pointer",
        backgroundColor: focused ? "rgba(255, 255, 255, 0.14)" : "transparent",
        outline: focused
          ? "1px solid rgba(255, 255, 255, 0.35)"
          : "1px solid transparent",
        transition: "background-color 0.1s ease",
      }}
    >
      <div
        ref={rowRef}
        onMouseEnter={() => setFocused(true)}
        onMouseLeave={() => setFocused(false)}
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: "8px",
          width: "100%",
          fontSize: "13px",
          opacity: dimmed && !focused ? 0.55 : 1,
        }}
      >
        <span
          style={{
            display: "flex",
            alignItems: "center",
            gap: "6px",
            minWidth: 0,
          }}
        >
          {isUnsaved && (
            <FaPlus style={{ color: "#66c0f4", flexShrink: 0, fontSize: "10px" }} />
          )}
          {!isUnsaved && isFavorite && (
            <FaStar style={{ color: "#f5c542", flexShrink: 0, fontSize: "11px" }} />
          )}
          <span
            style={{
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            {label}
          </span>
        </span>
        <span
          style={{
            flexShrink: 0,
            fontSize: "12px",
            color: statusColor ?? "inherit",
          }}
        >
          {status}
        </span>
      </div>
    </Focusable>
  );
}

function Content() {
  const [active, setActive] = useState(false);
  const [openSeconds, setOpenSeconds] = useState(0);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<SavedController[]>([]);
  const [unsaved, setUnsaved] = useState<UnsavedController[]>([]);

  const refresh = async () => {
    try {
      const res = await getStatus();
      setActive(res.active);
      setOpenSeconds(res.open_seconds);
      setSaved(res.saved);
      setUnsaved(res.unsaved);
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

  const onOpenPairing = async () => {
    setBusy(true);
    try {
      const next = await setOpenPairing(openSeconds > 0 ? 0 : 60);
      setOpenSeconds(next);
    } finally {
      setBusy(false);
      refresh();
    }
  };

  const handleToggleFavorite = async (mac: string) => {
    await toggleFavorite(mac);
    refresh();
  };

  const openEditModal = (
    mac: string,
    initialAlias: string,
    initialRemove: boolean,
    initialFavorite: boolean,
    isExisting: boolean
  ) => {
    showModal(
      <EditControllerModal
        mac={mac}
        initialAlias={initialAlias}
        initialRemove={initialRemove}
        initialFavorite={initialFavorite}
        isExisting={isExisting}
        onSaved={refresh}
      />
    );
  };

  const hasAny = unsaved.length > 0 || saved.length > 0;

  return (
    <>
      <PanelSection title="Pairing Controls">
        <PanelSectionRow>
          <ToggleField
            label="Pairing Mode (Saved)"
            description={
              active
                ? "Scanning for saved controllers — turn off once connected"
                : "Idle (default Bluetooth behavior)"
            }
            checked={active}
            disabled={busy}
            onChange={onToggle}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={onOpenPairing}>
            {openSeconds > 0
              ? `Cancel Open Pairing (${openSeconds}s)`
              : "Pair Any Gamepad (60s)"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Controllers">
        <PanelSectionRow>
          {!hasAny ? (
            <div style={{ fontSize: "13px", opacity: 0.65, padding: "4px 0" }}>
              No controllers yet. Use Pair Any Gamepad above to add one.
            </div>
          ) : (
            <Focusable
              flow-children="column"
              style={{
                maxHeight: "220px",
                overflowY: "auto",
                overflowX: "hidden",
                display: "flex",
                flexDirection: "column",
                gap: "2px",
                width: "100%",
              }}
            >
              {unsaved.map((u) => (
                <ControllerRow
                  key={u.mac}
                  label={u.name}
                  status="Save"
                  statusColor="#66c0f4"
                  isUnsaved
                  onSelect={() =>
                    openEditModal(u.mac, u.name, u.suggested_remove, false, false)
                  }
                />
              ))}
              {saved.map((c) => (
                <ControllerRow
                  key={c.mac}
                  label={c.alias}
                  status={c.connected ? "Connected" : "Offline"}
                  statusColor={c.connected ? "#a4d007" : undefined}
                  dimmed={!c.connected}
                  isFavorite={c.favorite}
                  onSelect={() =>
                    openEditModal(
                      c.mac,
                      c.alias,
                      c.remove_on_disconnect,
                      c.favorite,
                      true
                    )
                  }
                  onToggleFavorite={() => handleToggleFavorite(c.mac)}
                />
              ))}
            </Focusable>
          )}
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}

export default definePlugin(() => ({
  name: "Controller Pairing Utility",
  titleView: <div className={staticClasses.Title}>Controller Pairing Utility</div>,
  content: <Content />,
  icon: <FaGamepad />,
}));
