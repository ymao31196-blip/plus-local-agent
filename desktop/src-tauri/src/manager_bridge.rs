//! Desktop-private, single-flight RPC. A deadline means "outcome unknown", not
//! "kill the service". Only a confirmed Stop, app exit, or a broken stream
//! retires the entire owned Job. Never replay an in-flight mutation.
use serde_json::{json, Value};
use std::{
    fs::{self, OpenOptions}, io::{self, BufRead, BufReader, Read, Write}, path::{Path, PathBuf},
    os::windows::{io::AsRawHandle, process::CommandExt},
    process::{Child, Command, Stdio}, sync::{atomic::{AtomicUsize, Ordering}, mpsc, Arc},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use windows_sys::Win32::{Foundation::{CloseHandle, HANDLE}, System::JobObjects::*};
const MAX_REPLY: usize = 4_000_000;
const WAITING: &str = "管理服务仍在处理上一项请求，结果尚未确认。可稍后刷新；如一直无响应，点击「停止 PLA 服务」后重新启动。";
const LOST: &str = "与本机管理服务的通信已中断。本次操作结果未确认，未自动重做；请刷新状态后重试。";
pub(crate) fn transport_uncertain(message: &str) -> bool { message == WAITING || message == LOST }
const STOPPING: &str = "已请求停止 PLA，未继续等待管理服务。";
#[derive(Clone, Default)]
pub(crate) struct StopSignal(Arc<AtomicUsize>);
pub(crate) struct StopGuard(StopSignal);
impl StopSignal {
    pub(crate) fn begin(&self) -> StopGuard {
        self.0.fetch_add(1, Ordering::SeqCst); StopGuard(self.clone())
    }
    fn active(&self) -> bool { self.0.load(Ordering::SeqCst) != 0 }
}
impl Drop for StopGuard { fn drop(&mut self) { self.0.0.fetch_sub(1, Ordering::SeqCst); } }

struct Job(HANDLE);
unsafe impl Send for Job {}
impl Drop for Job { fn drop(&mut self) { unsafe { CloseHandle(self.0); } } }
impl Job {
    fn new() -> io::Result<Self> { unsafe {
        let h = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if h.is_null() { return Err(io::Error::last_os_error()); }
        let job = Self(h);
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(h, JobObjectExtendedLimitInformation, &limits as *const _ as _, std::mem::size_of_val(&limits) as u32) == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(job)
    }}
}
struct Session {
    child: Child, job: Job, input: mpsc::SyncSender<String>,
    output: mpsc::Receiver<Result<String, &'static str>>,
}
impl Session {
    fn empty(&self) -> bool {
        unsafe {
            let mut info: JOBOBJECT_BASIC_ACCOUNTING_INFORMATION = std::mem::zeroed();
            QueryInformationJobObject(self.job.0, JobObjectBasicAccountingInformation,
                &mut info as *mut _ as _, std::mem::size_of_val(&info) as u32,
                std::ptr::null_mut()) != 0 && info.ActiveProcesses == 0
        }
    }
    fn end_owned(&mut self) -> bool {
        // The process that answers RPCs may exit before its sidecars. A closed
        // Manager handle alone is not proof that the rest of the Job stopped.
        unsafe { TerminateJobObject(self.job.0, 1); }
        let at = Instant::now();
        while !self.empty() {
            if at.elapsed() >= Duration::from_millis(1500) { return false; }
            std::thread::sleep(Duration::from_millis(25));
        }
        true
    }
}

// Record only approved command labels and fixed diagnostic events, never RPC
// bodies, stdout or raw stderr (a provider could print credentials there).
fn note(data: &Path, msg: &str) {
    let dir = data.join("logs");
    if fs::create_dir_all(&dir).is_err() { return; }
    let path = dir.join("manager-bridge.log");
    if fs::metadata(&path).is_ok_and(|m| m.len() >= 256 * 1024) {
        let old = dir.join("manager-bridge.previous.log");
        let _ = fs::remove_file(&old);
        let _ = fs::rename(&path, old);
    }
    if let Ok(mut out) = OpenOptions::new().create(true).append(true).open(path) {
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs();
        let _ = writeln!(out, "{ts} {msg}");
    }
}
fn budget(cmd: &str) -> Duration {
    Duration::from_secs(match cmd { "start" | "status" | "connect" => 240, "stop" => 15, _ => 100 })
}
fn reply(line: &str) -> Result<Result<Value, String>, &'static str> {
    let v: Value = serde_json::from_str(line).map_err(|_| "invalid_json")?;
    match v.get("ok").and_then(Value::as_bool) {
        Some(true) => v.get("result").cloned().map(Ok).ok_or("missing_result"),
        Some(false) => v.get("error").and_then(Value::as_str).map(|s| Err(s.to_owned())).ok_or("missing_error"),
        None => Err("missing_status"),
    }
}
pub(crate) struct Bridge {
    resources: PathBuf, data: PathBuf, signal: StopSignal, protected_update: fn()->bool, session: Option<Session>,
    pending: Option<(String, Instant)>, retiring: bool,
    #[cfg(test)] fixture: Option<PathBuf>,
}
impl Bridge {
    pub(crate) fn new(resources: PathBuf, data: PathBuf, signal: StopSignal, protected_update: fn()->bool) -> Self {
        Self { resources, data, signal, protected_update, session: None, pending: None, retiring: false, #[cfg(test)] fixture: None }
    }
    fn spawn(&self) -> io::Result<Session> {
        let mut cmd = Command::new(self.resources.join("runtime/pla-runtime.exe"));
        cmd.args(["manager","--data-dir"]).arg(&self.data).arg("--resources").arg(&self.resources);
        #[cfg(test)]
        if let Some(fix) = &self.fixture {
            cmd = Command::new(PathBuf::from(std::env::var_os("SystemRoot").unwrap()).join("System32/WindowsPowerShell/v1.0/powershell.exe"));
            cmd.args(["-NoProfile","-NonInteractive","-File"]).arg(fix).current_dir(&self.data);
        }
        let job = Job::new()?;
        let mut child = cmd.env("PYTHONDONTWRITEBYTECODE","1").stdin(Stdio::piped()).stdout(Stdio::piped())
            .stderr(Stdio::piped()).creation_flags(0x08000000).spawn()?;
        if unsafe { AssignProcessToJobObject(job.0, child.as_raw_handle() as HANDLE) } == 0 {
            let e = io::Error::last_os_error(); let _ = child.kill(); return Err(e);
        }
        let mut input = child.stdin.take().expect("piped stdin"); let out = child.stdout.take().expect("piped stdout");
        let mut err = child.stderr.take().expect("piped stderr");
        let (tx, rx) = mpsc::sync_channel::<String>(1); let (frames, output) = mpsc::sync_channel(3);
        let write_err = frames.clone();
        std::thread::spawn(move || { for s in rx {
            if writeln!(input,"{s}").and_then(|_| input.flush()).is_err() {
                let _ = write_err.send(Err("input_closed")); break;
            }
        }});
        std::thread::spawn(move || {
            let mut rd = BufReader::new(out);
            loop {
                let mut buf = Vec::new();
                let f = match rd.by_ref().take((MAX_REPLY + 1) as u64).read_until(b'\n', &mut buf) {
                    Ok(0) => Err("output_closed"),
                    Ok(n) if n <= MAX_REPLY && buf.last() == Some(&b'\n') => String::from_utf8(buf).map_err(|_| "invalid_utf8"),
                    Ok(_) => Err("oversized_or_incomplete_reply"),
                    Err(_) => Err("output_read_error"),
                };
                let end = f.is_err();
                if frames.send(f).is_err() || end { break; }
            }
        });
        let logs = self.data.clone();
        std::thread::spawn(move || {
            let mut buf = [0u8; 4096]; let mut n = 0u64;
            loop { match err.read(&mut buf) {
                Ok(0) | Err(_) => break, Ok(k) => { if n == 0 { note(&logs, "manager_stderr_seen (content redacted)"); } n += k as u64; }
            }}
            if n != 0 { note(&logs,&format!("manager_stderr_closed bytes={n}")); }
        });
        note(&self.data, &format!("manager_started pid={}",child.id()));
        Ok(Session { child, job, input: tx, output })
    }
    fn retire(&mut self, reason: &str) -> bool {
        let elapsed = self.pending.take().map(|(cmd, at)| format!(" command={cmd} elapsed_ms={}",at.elapsed().as_millis())).unwrap_or_default();
        if let Some(s) = self.session.as_mut() {
            let code = s.child.try_wait().ok().flatten().and_then(|v| v.code());
            let verified = s.end_owned();
            note(&self.data,&format!("manager_retire reason={reason} exit_code={code:?} job_empty={verified}{elapsed}"));
            self.retiring = !verified;
            if verified { self.session.take(); }
            return verified;
        }
        true
    }
    fn check_retired(&mut self) -> Result<(), String> {
        if self.retiring {
            if !self.session.as_ref().is_some_and(Session::empty) {
                return Err("尚未确认旧服务已完全停止，没有启动第二份服务。请稍后刷新或彻底退出 PLA 后重试。".into());
            }
            self.session.take();
            self.retiring=false;
        }
        Ok(())
    }
    // Never treat a prior reply as belonging to a new request.
    fn drain(&mut self) -> Result<(),String> {
        if self.pending.is_none() { return Ok(()); }
        match self.session.as_ref().expect("pending session").output.try_recv() {
            Ok(Ok(line)) => match reply(&line) {
                Ok(outcome) => {
                    let (name,at)=self.pending.take().unwrap();
                    note(&self.data,&format!("late_reply command={name} ok={} elapsed_ms={}",outcome.is_ok(),at.elapsed().as_millis()));
                    if outcome.is_err() { return Err("上一项操作稍后返回了失败。本次请求未执行；请刷新状态，再决定是否重试。".into()); }
                    Ok(())
                }
                Err(reason) => { self.retire(reason); Err(LOST.into()) }
            },
            Err(mpsc::TryRecvError::Empty) => Err(WAITING.into()),
            _ => { self.retire("lost_pending_stream"); Err(LOST.into()) }
        }
    }
    pub(crate) fn call(&mut self, command:&str, args:Value) -> Result<Value,String> {
        self.call_within(command,args,budget(command))
    }
    fn call_within(&mut self, command:&str, args:Value, limit:Duration) -> Result<Value,String> {
        if self.signal.active() && command != "stop" && !(command == "update_preflight" && (self.protected_update)()) { return Err(STOPPING.into()); }
        self.check_retired()?;
        self.drain()?;
        let msg = json!({"command":command,"args":args}).to_string();
        if msg.len() > 512000 { return Err("Request too large".into()); }
        if self.session.is_none() { self.session=Some(self.spawn().map_err(|e|{
            note(&self.data,&format!("manager_spawn_failed os_code={:?}",e.raw_os_error()));
            format!("本机管理服务无法启动（{}）。请检查安装文件，再刷新重试。",e)
        })?); }
        let at=Instant::now();
        self.pending=Some((command.to_string(),at));
        if self.session.as_ref().unwrap().input.try_send(msg).is_err() {
            self.retire("input_closed"); return Err(LOST.into());
        }
        loop {
            if self.signal.active() && command != "stop" && !(command == "update_preflight" && (self.protected_update)()) {
                note(&self.data,&format!("interrupted_by_stop command={command}")); return Err(STOPPING.into());
            }
            let left=limit.saturating_sub(at.elapsed());
            if left.is_zero() {
                note(&self.data,&format!("wait_expired command={command} elapsed_ms={} retained=true",at.elapsed().as_millis()));
                return Err(WAITING.into());
            }
            let s=self.session.as_ref().unwrap();
            match s.output.recv_timeout(left.min(Duration::from_millis(200))) {
                Ok(Ok(line)) => match reply(&line) {
                    Ok(outcome) => {
                        self.pending=None;
                        if outcome.is_err() || at.elapsed() >= Duration::from_secs(15) {
                            note(&self.data,&format!("reply command={command} ok={} elapsed_ms={}",outcome.is_ok(),at.elapsed().as_millis()));
                        }
                        return outcome;
                    }
                    Err(reason) => { self.retire(reason); return Err(LOST.into()); }
                },
                Ok(Err(reason)) => { self.retire(reason); return Err(LOST.into()); }
                Err(mpsc::RecvTimeoutError::Disconnected) => { self.retire("reader_disconnected"); return Err(LOST.into()); }
                Err(mpsc::RecvTimeoutError::Timeout) => {}
            }
        }
    }
    // Only called by an explicitly confirmed Stop, or during app exit.
    pub(crate) fn stop(&mut self, exiting:bool) -> Result<Value,String> {
        if self.session.is_none() { return Ok(json!({"runtime":"stopped","tunnel":"stopped"})); }
        // Give the previous operation a chance to have ended on its own. If
        // still outstanding, sending "stop" down the same stream is unsafe.
        let _ = self.drain();
        if self.session.is_none() || self.pending.is_some() || self.retiring {
            if !self.retire("explicit_stop_of_pending_request") { return Err("已请求停止，但尚未确认所有本机服务已退出；请稍后刷新。".into()); }
            return Ok(json!({"outcome":"owned_processes_closed"}));
        }
        let wait=if exiting { Duration::from_secs(2) } else { budget("stop") };
        let result=self.call_within("stop",json!({}),wait);
        if result.is_err() && self.pending.is_some() {
            if !self.retire("explicit_stop_deadline") { return Err("停止结果仍待确认，请稍后刷新。".into()); } return Ok(json!({"outcome":"owned_processes_closed"}));
        }
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{path::PathBuf, sync::atomic::AtomicUsize, thread};
    static ID: AtomicUsize=AtomicUsize::new(0);
    struct Fixture { bridge: Option<Bridge>, dir: PathBuf }
    impl Fixture {
        fn new() -> Self {
            let dir=std::env::temp_dir().join(format!("pla-private-rpc-test-{}-{}",std::process::id(),ID.fetch_add(1,Ordering::Relaxed)));
            fs::create_dir(&dir).unwrap();
            let file=dir.join("fake.ps1");
            // Purpose-built test manager, not the user's Runtime or configuration.
            fs::write(&file,r#"$ErrorActionPreference='Stop'
while ($null -ne ($line=[Console]::ReadLine())) {
  $v=$line|ConvertFrom-Json
  if ($v.command -eq 'quit_pipe') { exit 17 }
  if ($v.command -eq 'invalid') { [Console]::WriteLine('{"not":"an envelope"}');continue }
  if ($v.command -eq 'fail') { [Console]::WriteLine('{"ok":false,"error":"fixture failure"}');continue }
  $delay=[int]$v.args.delay
  if($delay -gt 0){[IO.File]::AppendAllText((Join-Path $pwd 'executions'),"x");Start-Sleep -Milliseconds $delay}
  if ($v.command -eq 'fail_after') { [Console]::WriteLine('{"ok":false,"error":"late fixture failure"}');continue }
  [Console]::WriteLine((@{ok=$true;result=@{pid=$pid;command=$v.command}}|ConvertTo-Json -Compress))
}"#).unwrap();
            let mut bridge=Bridge::new(PathBuf::new(),dir.clone(),StopSignal::default(),||false);
            bridge.fixture=Some(file);
            Self{bridge:Some(bridge),dir}
        }
        fn b(&mut self)->&mut Bridge{self.bridge.as_mut().unwrap()}
    }
    impl Drop for Fixture {fn drop(&mut self){drop(self.bridge.take());let _=fs::remove_dir_all(&self.dir);}}
    #[test] fn application_error_does_not_retire_but_broken_or_invalid_frames_do() {
        let mut f=Fixture::new();let first=f.b().call("status",json!({})).unwrap();
        assert_eq!(f.b().call("fail",json!({})).unwrap_err(),"fixture failure");
        assert_eq!(f.b().call("status",json!({})).unwrap()["pid"],first["pid"]);
        assert_eq!(f.b().call("quit_pipe",json!({})).unwrap_err(),LOST);
        let next=f.b().call("status",json!({})).unwrap();
        assert_ne!(first["pid"],next["pid"]);
        assert_eq!(f.b().call("invalid",json!({})).unwrap_err(),LOST);
        assert_ne!(f.b().call("status",json!({})).unwrap()["pid"],next["pid"]);
    }
    #[test] fn late_response_is_drained_without_kill_misassociation_or_replay() {
        let mut f=Fixture::new();let first=f.b().call("status",json!({})).unwrap();
        assert_eq!(f.b().call_within("start",json!({"delay":550}),Duration::from_millis(60)).unwrap_err(),WAITING);
        assert_eq!(f.b().call("status",json!({})).unwrap_err(),WAITING);
        let t=Instant::now();loop {match f.b().call("status",json!({})) {
            Ok(v)=>{assert_eq!(v["pid"],first["pid"]);assert_eq!(v["command"],"status");break},
            Err(e) if e==WAITING && t.elapsed()<Duration::from_secs(5)=>thread::sleep(Duration::from_millis(40)),
            Err(e)=>panic!("{e}"),
        }}
        assert_eq!(fs::read_to_string(f.dir.join("executions")).unwrap(),"x");
    }
    #[test] fn late_manager_error_is_reported_once_without_dispatching_next_request() {
        let mut f=Fixture::new(); let first=f.b().call("status",json!({})).unwrap();
        assert_eq!(f.b().call_within("fail_after",json!({"delay":400}),Duration::from_millis(50)).unwrap_err(),WAITING);
        let at=Instant::now();loop {
            let e=f.b().call("status",json!({})).expect_err("late error must not masquerade as status");
            if e.contains("上一项操作稍后返回了失败") {break}
            assert!(e==WAITING && at.elapsed()<Duration::from_secs(5));thread::sleep(Duration::from_millis(30));
        }
        assert_eq!(f.b().call("status",json!({})).unwrap()["pid"],first["pid"]);
        assert!(fs::read_to_string(f.dir.join("logs/manager-bridge.log")).unwrap().contains("late_reply command=fail_after ok=false"));
    }
    #[test] fn stop_does_not_interrupt_reserved_signed_update_preflight() {
        let mut f=Fixture::new();
        let _guard=f.b().signal.begin(); f.b().protected_update=||true;
        assert!(f.b().call("status",json!({})).is_err());
        assert_eq!(f.b().call("update_preflight",json!({})).unwrap()["command"],"update_preflight");
    }
    #[test] fn confirmed_stop_interrupts_unrelated_wait_and_allows_restart() {
        let mut f=Fixture::new();let previous=f.b().call("status",json!({})).unwrap();
        let signal=f.b().signal.clone();
        let (sent,received)=mpsc::channel(); let (release,released)=mpsc::channel();
        let marker=f.dir.join("executions");
        let worker=thread::spawn(move||{
            let start=Instant::now();
            while !marker.exists() && start.elapsed()<Duration::from_secs(5){thread::sleep(Duration::from_millis(20));}
            let _stop=signal.begin();sent.send(()).unwrap();let _=released.recv_timeout(Duration::from_secs(7));
        });
        let at=Instant::now();assert_eq!(f.b().call("verify",json!({"delay":50000})).unwrap_err(),STOPPING);
        received.recv().unwrap();
        f.b().stop(false).unwrap();assert!(at.elapsed()<Duration::from_secs(6));
        release.send(()).unwrap();worker.join().unwrap();
        assert_ne!(f.b().call("start",json!({})).unwrap()["pid"],previous["pid"]);
    }
    #[test] #[ignore="wall-clock acceptance for Amber's 100 second regression"]
    fn real_105_second_start_returns_without_losing_session() {
        let mut f=Fixture::new();let previous=f.b().call("status",json!({})).unwrap();
        let at=Instant::now();
        let result=f.b().call("start",json!({"delay":105000})).unwrap();
        assert!(at.elapsed()>=Duration::from_secs(105));
        assert_eq!(result["pid"],previous["pid"]);
        assert_eq!(f.b().call("status",json!({})).unwrap()["pid"],previous["pid"]);
    }
}
