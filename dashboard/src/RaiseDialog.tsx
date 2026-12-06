import { useEffect, useState } from "react";
import { ApiError, raiseIncident } from "./api";
import { Button } from "./components/ui/button";
import { Dialog } from "./components/ui/dialog";
import { Select } from "./components/ui/select";
import { TextArea } from "./components/ui/text-area";
import { TextField } from "./components/ui/text-field";

export const MAX_SYMPTOM = 2000;
// Blank sends no affected_service, so the API applies its configured default (AISRE_SERVICE).
const SERVICES = [{ value: "", label: "Default service" }];

export function RaiseDialog({ open, onClose, onRaised }: { open: boolean; onClose: () => void; onRaised: () => void }) {
  const [symptom, setSymptom] = useState("");
  const [when, setWhen] = useState("");
  const [service, setService] = useState("");
  const [error, setError] = useState<string>();
  const [formError, setFormError] = useState<string>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) (setError(undefined), setFormError(undefined));
  }, [open]);

  const submit = async () => {
    const text = symptom.trim();
    setFormError(undefined);
    if (!text) return setError("Symptom is required");
    if (text.length > MAX_SYMPTOM) return setError(`Symptom must be at most ${MAX_SYMPTOM} characters`);
    setError(undefined);
    setBusy(true);
    try {
      await raiseIncident({
        symptom: text,
        detected_at: when ? new Date(when).toISOString() : undefined,
        affected_service: service || undefined,
      });
      setSymptom("");
      setWhen("");
      onRaised();
      onClose();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      if (e instanceof ApiError && e.field === "symptom") setError(msg);
      else setFormError(msg);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title="Raise incident"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button loading={busy} onClick={() => void submit()}>Raise</Button>
        </>
      }
    >
      <form className="form" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <TextArea
          label="Symptom — what you see, in your words"
          placeholder="e.g. checkout returns errors"
          value={symptom}
          error={error}
          onChange={(e) => setSymptom(e.target.value)}
          onSubmitShortcut={() => void submit()}
        />
        <TextField label="Detection time" optional type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
        <Select label="Affected service" optional options={SERVICES} value={service} onChange={setService} />
        <p className="form-note">Filled in for you: Environment production · Source manual, dashboard</p>
        {formError && <p className="form-error" role="alert">{formError}</p>}
      </form>
    </Dialog>
  );
}
