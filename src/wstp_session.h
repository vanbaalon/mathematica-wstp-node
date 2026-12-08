#pragma once

#include "types.h"
#include "kernel_state.h"
#include "evaluate_worker.h"
#include <napi.h>
#include <wstp.h>

#include <atomic>
#include <chrono>
#include <deque>
#include <mutex>
#include <queue>
#include <string>
#ifdef _WIN32
#  include <sys/types.h>
#  ifndef pid_t
     typedef int pid_t;
#  endif
#else
#  include <sys/types.h>
#endif
#include <thread>
#include <unordered_map>
#include <vector>

#ifdef _WIN32
#define WOLFBOOK_WSTP_CALLBACK __stdcall
#else
#define WOLFBOOK_WSTP_CALLBACK
#endif

// ===========================================================================
// WstpSession  —  JS class:  new WstpSession(kernelPath?)
// ===========================================================================
class WstpSession : public Napi::ObjectWrap<WstpSession> {
public:
    static Napi::Object Init(Napi::Env env, Napi::Object exports);

    WstpSession(const Napi::CallbackInfo& info);
    ~WstpSession();

    Napi::Value Evaluate         (const Napi::CallbackInfo& info);
    Napi::Value Sub              (const Napi::CallbackInfo& info);
    Napi::Value SubWhenIdle      (const Napi::CallbackInfo& info);
    Napi::Value SubAuto          (const Napi::CallbackInfo& info);
    Napi::Value ExitDialog       (const Napi::CallbackInfo& info);
    Napi::Value DialogEval       (const Napi::CallbackInfo& info);
    Napi::Value Interrupt        (const Napi::CallbackInfo& info);
    Napi::Value Abort            (const Napi::CallbackInfo& info);
    Napi::Value CloseAllDialogs  (const Napi::CallbackInfo& info);
    Napi::Value CreateSubsession (const Napi::CallbackInfo& info);
    Napi::Value Close            (const Napi::CallbackInfo& info);
    Napi::Value BeginClose       (const Napi::CallbackInfo& info);
    Napi::Value Terminate        (const Napi::CallbackInfo& info);
    // activate(timeoutMs) → Promise<{pid}>: deferred launch off the JS thread.
    Napi::Value Activate(const Napi::CallbackInfo& info);
    Napi::Value CanClose         (const Napi::CallbackInfo& info);
    Napi::Value RegisterDynamic      (const Napi::CallbackInfo& info);
    Napi::Value UnregisterDynamic    (const Napi::CallbackInfo& info);
    Napi::Value ClearDynamicRegistry (const Napi::CallbackInfo& info);
    Napi::Value GetDynamicResults    (const Napi::CallbackInfo& info);
    Napi::Value SetDynamicInterval   (const Napi::CallbackInfo& info);
    Napi::Value SetDynAutoMode       (const Napi::CallbackInfo& info);

    // Accessors
    Napi::Value IsOpen       (const Napi::CallbackInfo& info);
    Napi::Value IsDialogOpen (const Napi::CallbackInfo& info);
    Napi::Value IsReady      (const Napi::CallbackInfo& info);
    Napi::Value IsLinkDead   (const Napi::CallbackInfo& info);
    Napi::Value KernelPid    (const Napi::CallbackInfo& info);
    Napi::Value DynamicActive   (const Napi::CallbackInfo& info);
    Napi::Value GetKernelStateName(const Napi::CallbackInfo& info);

    // Called from EvaluateWorker lambda (must be public)
    void DrainAutoResults   (Napi::Env env);
    void PromoteAutoToWhenIdle();

private:
    // -----------------------------------------------------------------------
    // Nested queue entry types
    // -----------------------------------------------------------------------
    struct QueuedEval {
        std::string             expr;
        EvalOptions             opts;
        Napi::Promise::Deferred deferred;
        int                     interactiveOverride = -1;
    };
    struct QueuedSubIdle {
        std::string             expr;
        Napi::Promise::Deferred deferred;
    };
    struct QueuedWhenIdle {
        std::string              expr;
        Napi::Promise::Deferred  deferred;
        std::chrono::steady_clock::time_point deadline =
            std::chrono::steady_clock::time_point::max();
    };

    // -----------------------------------------------------------------------
    // Private helpers
    // -----------------------------------------------------------------------
    void MaybeStartNext();
    void StartSubIdleWorker (QueuedSubIdle  item);
    void StartWhenIdleWorker(QueuedWhenIdle item);
    void FlushDialogQueueWithError(const std::string& errMsg);
    void StartDynTimer();
    void CleanUp();

    static bool WarmUpOutputRouting(WSLINK lp);
    static pid_t FetchKernelPid(WSLINK lp);
    static int WOLFBOOK_WSTP_CALLBACK YieldOnClose(WSLINK lp, WSYieldParameters);
    static int WOLFBOOK_WSTP_CALLBACK YieldOnActivate(WSLINK lp, WSYieldParameters);
    static int64_t SteadyNowNs();
    std::string LaunchAndActivate();

    // -----------------------------------------------------------------------
    // Data members
    // -----------------------------------------------------------------------
    WSEnvironment               wsEnv_;
    WSLINK                      lp_;
    WSYieldFunctionObject       closeYielder_ = nullptr;
    // Deferred activation (opts.deferActivate + activate()).
    std::string                 kernelPath_;
    std::string                 launchLinkName_;
    WSYieldFunctionObject       activateYielder_ = nullptr;
    std::atomic<bool>           activateCancel_{false};
    std::atomic<bool>           activating_{false};
    std::atomic<int64_t>        activateDeadlineNs_{0};
    int                         activateTimeoutMs_ = 0;
    bool                        activateTimedOut_ = false;
    // Read by the Dynamic timer and written by main-thread cleanup.
    std::atomic<bool>           open_{false};
    bool                        interactiveMode_ = false;
    pid_t                       kernelPid_    = 0;
    bool                        kernelKilled_ = false;
    std::atomic<int64_t>        nextLine_{1};
    std::atomic<bool>           abortFlag_{false};
    std::atomic<bool>           busy_{false};
    std::atomic<bool>           evalActive_{false};
    std::atomic<bool>           workerReadingLink_{false};
    std::atomic<bool>           linkDead_{false};

    std::mutex                  queueMutex_;
    std::queue<QueuedEval>      queue_;
    std::queue<QueuedSubIdle>   subIdleQueue_;
    std::queue<QueuedWhenIdle>  whenIdleQueue_;

    std::mutex                  dialogMutex_;
    std::queue<DialogRequest>   dialogQueue_;
    std::atomic<bool>           dialogPending_{false};
    std::atomic<bool>           dialogOpen_{false};
    KernelStatus                ks_;  // multi-dimensional kernel state

    // Dynamic evaluation state (Phase 2)
    std::mutex                            dynMutex_;
    std::vector<DynRegistration>          dynRegistry_;
    std::vector<DynResult>                dynResults_;
    std::atomic<int>                      dynIntervalMs_{0};
    std::atomic<bool>                     dynAutoMode_{false};
    int                                   dynTaskInstalledInterval_{0};
    std::chrono::steady_clock::time_point dynLastEval_{};
    std::thread                           dynTimerThread_;
    std::atomic<bool>                     dynTimerRunning_{false};
    // menuPktPending_: true iff WSInterruptMessage sent and MENUPKT not yet
    // consumed.  See ARCHITECTURE.md §Interrupt/Dialog refactoring.
    // ONLY cleared by MENUPKT handlers in drain.cc — never by done callbacks.
    std::atomic<bool>                     menuPktPending_{false};
    // Timestamp when menuPktPending_ was last set true (timer thread only writes).
    std::chrono::steady_clock::time_point menuPktSentAt_{};
    SentLog                               dynSentLog_;

    // subAuto() state
    std::atomic<size_t>                                autoNextId_{0};
    std::mutex                                         autoMutex_;
    std::deque<AutoExprEntry>                          autoExprQueue_;
    std::vector<AutoResultEntry>                       autoCompleted_;
    std::unordered_map<size_t, Napi::Promise::Deferred> autoDeferreds_;
    Napi::ThreadSafeFunction                           autoResolverTsfn_;
    std::atomic<bool>                                  autoTsfnActive_{false};
};
