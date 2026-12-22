using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using SigCoreCommon;

namespace SigCoreServer {
    // Register before capturing current state. Hold subsequent notifications
    // for this subscriber only until its baseline is delivered, so a delta
    // cannot be overwritten by the initial snapshot. Never hold a shared
    // lock while writing to the socket or reading hardware state.
    internal sealed class SubscriptionDelivery {
        internal const int MaxPending = 1024;
        private readonly object gate = new object();
        private readonly ISession session;
        private readonly Action disconnect;
        private readonly Queue<SigCoreMessage> pending = new Queue<SigCoreMessage>();
        private bool ready;
        private bool cancelled;

        internal SubscriptionDelivery(ISession session, Action disconnect) {
            this.session = session;
            this.disconnect = disconnect;
        }

        internal Task PublishAsync(SigCoreMessage message) {
            bool overflow = false;
            lock (gate) {
                if (cancelled || !session.IsConnected)
                    return Task.CompletedTask;
                if (!ready) {
                    if (pending.Count < MaxPending) {
                        pending.Enqueue(message);
                        return Task.CompletedTask;
                    }
                    // A client that cannot consume its baseline must reconnect.
                    // Silently dropping queued updates would leave stale values.
                    cancelled = true;
                    pending.Clear();
                    overflow = true;
                }
            }
            if (overflow) {
                disconnect();
                return Task.CompletedTask;
            }
            return session.SendOrDiscard(message);
        }

        internal async Task<bool> SendInitialAsync(IEnumerable<SigCoreMessage> messages) {
            foreach (SigCoreMessage message in messages) {
                if (IsCancelled())
                    return false;
                await session.Send(message).ConfigureAwait(false);
            }

            // Keep the gate closed while draining deltas. New notifications
            // can enqueue concurrently, including while we send a queued delta.
            while (true) {
                SigCoreMessage message;
                lock (gate) {
                    if (cancelled || !session.IsConnected)
                        return false;
                    if (pending.Count == 0) {
                        ready = true;
                        return true;
                    }
                    message = pending.Dequeue();
                }
                await session.Send(message).ConfigureAwait(false);
            }
        }

        private bool IsCancelled() {
            lock (gate)
                return cancelled || !session.IsConnected;
        }

        internal void Cancel() {
            lock (gate) {
                cancelled = true;
                pending.Clear();
            }
        }
    }

    // This is a read-only snapshot. In particular, readPid must return all
    // current fields without consuming the shared PID delta cache.
    internal static class SubscriptionSnapshot {
        internal static IReadOnlyList<SigCoreMessage> Capture(
            Func<uint, bool> readDin, Func<uint, double> readAin,
            Func<uint, bool> readRelay, Func<uint, (double, bool)> readAout,
            Func<uint, JObject> readPid, Func<string> readLoggerStatus,
            Func<bool> readLogging) {
            var messages = new List<SigCoreMessage>(19);
            var din = new bool[8];
            var ain = new double[4];
            for (uint i = 0; i < din.Length; i++) din[i] = readDin(i);
            for (uint i = 0; i < ain.Length; i++) ain[i] = readAin(i);
            messages.Add(SigCoreMessage.CreateDInChangeAlert(din));
            messages.Add(SigCoreMessage.CreateAInChangeAlert(ain));

            for (uint i = 0; i < 8; i++)
                messages.Add(SigCoreMessage.CreateRelayChangeAlert(i, readRelay(i)));
            for (uint i = 0; i < 4; i++) {
                (double value, bool auto) = readAout(i);
                messages.Add(SigCoreMessage.CreateAOutChangeAlert(i, value, auto));
                messages.Add(SigCoreMessage.CreatePIDCurValChangeAlert(i, readPid(i)));
            }
            messages.Add(SigCoreMessage.CreateLoggingStatus(readLoggerStatus(), readLogging()));
            return messages;
        }
    }
}
