"""Exercise the actual native timer/cleanup prefix with fake WSTP, under ASan.
No Wolfram process, session or installed addon is started or changed.
"""
from pathlib import Path
import subprocess, tempfile
root = Path(__file__).resolve().parents[1]
source = (root / "src/wstp_session.cc").read_text()
start = source[source.index("void WstpSession::StartDynTimer() {"):source.index("// CleanUp", source.index("void WstpSession::StartDynTimer() {"))]
start = start[:start.rfind("// ---------------------------------------------------------------------------")]
cleanup = source[source.index("void WstpSession::CleanUp() {"):source.index("    if (autoTsfnActive_.load())", source.index("void WstpSession::CleanUp() {"))] + "}\n"
code = r'''#include <atomic>
#include <thread>
#include <mutex>
#include <map>
#include <vector>
#include <chrono>
#include <algorithm>
#include <string>
#include <memory>
#include <cassert>
using namespace std::chrono;
static void DiagLog(const std::string&) {}
enum class LinkState { Alive }; enum class AbortState { None }; enum class DialogState { None };
static LinkState GetLink(int) { return LinkState::Alive; }
static AbortState GetAbort(int) { return AbortState::None; }
static DialogState GetDialog(int) { return DialogState::None; }
constexpr int WSInterruptMessage = 1;
struct Log { void append(const char*) {} };
struct WstpSession {
    std::atomic<bool> open_{true}, dynTimerRunning_{false}, menuPktPending_{false}, dialogOpen_{false}, busy_{false}, workerReadingLink_{true}, linkDead_{false};
    std::atomic<int> dynIntervalMs_{0};
    steady_clock::time_point dynLastEval_{steady_clock::now()}, menuPktSentAt_{};
    std::thread dynTimerThread_;
    std::mutex dynMutex_, autoMutex_;
    std::map<int,int> dynRegistry_, autoExprQueue_;
    int ks_ = 0; Log dynSentLog_; void* lp_ = this;
    bool linkClosed = false;
    void StartDynTimer(); void CleanUp();
    ~WstpSession() { CleanUp(); linkClosed = true; }
};
static std::atomic<int> sent{0};
static void WSPutMessage(void* p, int) { assert(!static_cast<WstpSession*>(p)->linkClosed); ++sent; }
''' + start + cleanup + r'''
int main() {
    // Sleeping idle timers and timers interrupting a long-running evaluation.
    for (int cycle=0; cycle<5; ++cycle) {
        std::vector<std::unique_ptr<WstpSession>> sessions;
        for (int i=0; i<20; ++i) {
            auto s = std::make_unique<WstpSession>();
            if (i%2) { s->busy_=true; s->dynIntervalMs_=1; s->dynRegistry_[1]=1; }
            s->StartDynTimer(); sessions.push_back(std::move(s));
        }
        std::this_thread::sleep_for(milliseconds(10));
        for (auto& s : sessions) {
            s->busy_=false; s->workerReadingLink_=false;
            s->CleanUp(); assert(!s->dynTimerRunning_); assert(!s->dynTimerThread_.joinable());
            s->linkClosed = true; s->CleanUp(); // close then GC cleanup is idempotent
        }
        sessions.clear();
    }
    assert(sent>0);
}
'''
with tempfile.TemporaryDirectory(prefix="wb-timer-test-") as d:
    cpp=Path(d)/"timer.cc"; exe=Path(d)/"timer"
    cpp.write_text(code)
    subprocess.run(["clang++", "-std=c++17", "-pthread", "-O2", "-fsanitize=address", "-g", str(cpp), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=30)
print("native timer lifetime: 100 idle/busy session teardowns passed under ASan")
