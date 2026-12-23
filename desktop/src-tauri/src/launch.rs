use std::sync::{Arc, Mutex};

// Desktop-local coordination only. It neither grants permission nor runs a command.
#[derive(Default)]
struct State {
    phase: &'static str,
    active: bool,
    cancelled: bool,
    closing: bool,
    interruptions: usize,
}

#[derive(Clone, Default)]
pub(crate) struct Lifecycle(Arc<Mutex<State>>);
pub(crate) struct Launch(Lifecycle);
pub(crate) struct Interruption(Lifecycle);

impl Lifecycle {
    pub(crate) fn begin(&self) -> Option<Launch> {
        let mut state = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if state.active || state.closing || state.interruptions != 0 {
            return None;
        }
        state.active = true;
        state.cancelled = false;
        state.phase = "checking";
        Some(Launch(self.clone()))
    }

    pub(crate) fn interrupt(&self) -> Interruption {
        let mut state = self.0.lock().unwrap_or_else(|e| e.into_inner());
        state.interruptions += 1;
        state.cancelled = true;
        Interruption(self.clone())
    }

    pub(crate) fn close(&self) {
        let mut state = self.0.lock().unwrap_or_else(|e| e.into_inner());
        state.closing = true;
        state.cancelled = true;
    }

    pub(crate) fn phase(&self) -> &'static str {
        let state = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if state.active { state.phase } else { "idle" }
    }
}

impl Launch {
    // Hold the coordination lock only while admitting a stage, not while its
    // IPC runs. An already admitted call can finish; Stop then owns cleanup.
    pub(crate) fn advance(&self, phase: &'static str) -> bool {
        let mut state = self.0.0.lock().unwrap_or_else(|e| e.into_inner());
        if state.cancelled || state.closing || state.interruptions != 0 {
            return false;
        }
        state.phase = phase;
        true
    }
}

impl Drop for Launch {
    fn drop(&mut self) {
        let mut state = self.0.0.lock().unwrap_or_else(|e| e.into_inner());
        state.active = false;
        state.phase = "idle";
    }
}

impl Drop for Interruption {
    fn drop(&mut self) {
        let mut state = self.0.0.lock().unwrap_or_else(|e| e.into_inner());
        state.interruptions -= 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_launch_is_shared_by_all_entrypoints() {
        let gate = Lifecycle::default();
        let current = gate.begin().unwrap();
        assert_eq!(gate.phase(), "checking");
        assert!(gate.clone().begin().is_none());
        assert!(current.advance("local"));
        assert_eq!(gate.phase(), "local");
        drop(current);
        assert_eq!(gate.phase(), "idle");
        assert!(gate.begin().is_some());
    }

    #[test]
    fn stop_or_update_denies_late_connect_and_new_start_until_done() {
        let gate = Lifecycle::default();
        let current = gate.begin().unwrap();
        assert!(current.advance("local"));
        let stopping = gate.interrupt();
        assert!(!current.advance("remote"));
        drop(current);
        assert!(gate.begin().is_none());
        drop(stopping);
        assert!(gate.begin().unwrap().advance("remote"));
    }

    #[test]
    fn stop_intent_outlives_its_barrier_for_the_old_launch() {
        let gate = Lifecycle::default();
        let current = gate.begin().unwrap();
        drop(gate.interrupt());
        assert!(!current.advance("reported"));
        drop(current);
        assert!(gate.begin().is_some());
    }

    #[test]
    fn closing_is_final_even_after_the_current_call_finishes() {
        let gate = Lifecycle::default();
        let current = gate.begin().unwrap();
        gate.close();
        assert!(!current.advance("remote"));
        drop(current);
        assert!(gate.begin().is_none());
    }
}
