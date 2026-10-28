"""Exercise the real cleanup implementation with fake WSTP under ASan.
No Wolfram process or native-addon session is launched.
"""
from pathlib import Path
import subprocess, tempfile
root=Path(__file__).resolve().parents[1]
source=(root/'src/wstp_session.cc').read_text()
cleanup=source[source.index('void WstpSession::CleanUp() {'):source.index('// WarmUpOutputRouting',source.index('void WstpSession::CleanUp() {'))]
cleanup=cleanup[:cleanup.rfind('// ---------------------------------------------------------------------------')].replace('kill(kernelPid_,','fakeKill(kernelPid_,')
code=r'''
#include <atomic>
#include <thread>
#include <mutex>
#include <map>
#include <queue>
#include <string>
#include <chrono>
#include <cassert>
#include <csignal>
namespace Napi {
struct Error {static Error New(int,const char*){return {};} int Value(){return 0;}};
}
static int rejected=0,closed=0,deinitialized=0,killed=0;
struct Deferred {int Env(){return 0;} void Reject(int){++rejected;}};
struct Tsfn {void Release(){}};
struct Ctx {void done(){}};
struct Options {bool hasOnPrint=false,hasOnMessage=false,hasOnDialogBegin=false,hasOnDialogPrint=false,hasOnDialogEnd=false;
 Tsfn onPrint,onMessage,onDialogBegin,onDialogPrint,onDialogEnd;Ctx* ctx=nullptr;};
struct Queued {Deferred deferred;Options opts;};
static void DiagLog(const std::string&){}
static void WSClose(void*){++closed;}
static void WSDestroyYieldFunction(void*){}
static void WSDeinitialize(void*){++deinitialized;}
static int fakeKill(int,int){++killed;return 0;}
struct WstpSession {
 std::atomic<bool> open_{true},workerReadingLink_{false},busy_{false},dynTimerRunning_{false},linkDead_{false},autoTsfnActive_{false},dialogOpen_{false};
 std::atomic<int> dynIntervalMs_{0};
 std::thread dynTimerThread_;
 Tsfn autoResolverTsfn_;
 std::map<int,Deferred> autoDeferreds_;
 std::mutex autoMutex_,queueMutex_;
 std::map<int,int> autoExprQueue_,autoCompleted_;
 std::queue<Queued> queue_,subIdleQueue_,whenIdleQueue_;
 void* lp_=this;void* wsEnv_=this;void* closeYielder_=this;
 int kernelPid_=123;bool kernelKilled_=false;
 void CleanUp();void FlushDialogQueueWithError(const char*){}
};
''' + cleanup + r'''
int main(){
 WstpSession target,other;
 target.workerReadingLink_=true;target.busy_=true;
 target.queue_.push({});target.subIdleQueue_.push({});target.whenIdleQueue_.push({});
 std::atomic<bool> finish{false};
 std::thread reader([&]{while(!finish.load()) std::this_thread::yield();
  assert(target.lp_ && target.wsEnv_);target.workerReadingLink_=false;});
 // A reader that exceeds ANY timeout must keep its memory/link intact.
 for(int i=0;i<100;++i){target.CleanUp();assert(closed==0 && deinitialized==0 && killed==0);}
 assert(other.open_ && other.lp_ && other.wsEnv_);
 finish=true;reader.join();
 // The native thread exited but its main-thread/TSFN callback is pending.
 target.CleanUp();assert(closed==0 && deinitialized==0);
 target.busy_=false;target.CleanUp();
 assert(closed==1 && deinitialized==1 && rejected==3 && killed==1);
 assert(!target.lp_ && !target.wsEnv_ && other.open_ && other.lp_);
 target.CleanUp();assert(closed==1 && deinitialized==1 && killed==1);
 other.CleanUp();assert(closed==2 && deinitialized==2);
}
'''
with tempfile.TemporaryDirectory(prefix='wb-close-isolation-') as d:
 cpp=Path(d)/'close.cc';exe=Path(d)/'close';cpp.write_text(code)
 compiler=subprocess.check_output(['xcrun','--sdk','macosx','--find','clang++'],text=True).strip()
 sdk=subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-path'],text=True).strip()
 subprocess.run([compiler,'-isysroot',sdk,'-std=c++17','-pthread','-O1','-fsanitize=address','-g',str(cpp),'-o',str(exe)],check=True)
 subprocess.run([str(exe)],check=True,timeout=20)
print('native close isolation: blocked readers, pending callbacks, peer sessions and idempotence passed under ASan')
