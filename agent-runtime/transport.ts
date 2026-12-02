import { redact } from './events.ts';

type RunMeta = { sessionId: string; runId: string };

/** Ordered stdout transport for protocol frames and durable-event acknowledgements. */
export class Transport {
  private output = Promise.resolve();
  private seq = 0;
  private acked = 0;
  private outputBytes = 0;
  private transportError: unknown;
  private active: RunMeta | undefined;
  private secrets: string[] = [];
  private readonly ackWaiters = new Set<() => void>();
  private readonly abort: () => void;

  constructor(abort: () => void) {
    this.abort = abort;
  }

  configure(active: RunMeta, secrets: string[]) {
    this.active = active;
    this.secrets = secrets;
  }

  nextSequence() {
    return ++this.seq;
  }

  send(type: string, body: any = {}) {
    const line = JSON.stringify({ protocolVersion: 2, ...this.active, type, ...redact(body, this.secrets) }) + '\n';
    this.outputBytes += Buffer.byteLength(line);
    if (this.outputBytes > 32_000_000) {
      this.transportError = Error('事件队列超限');
      this.abort();
      return;
    }
    this.output = this.output
      .then(
        () =>
          new Promise<void>((resolve, reject) =>
            process.stdout.write(line, (error) => {
              this.outputBytes -= Buffer.byteLength(line);
              error ? reject(error) : resolve();
            }),
          ),
      )
      .catch((error) => {
        this.transportError = error;
        this.abort();
      });
  }

  ack(seq: number) {
    this.acked = Math.max(this.acked, seq);
    for (const check of this.ackWaiters) check();
  }

  async flush() {
    await this.output;
    if (this.transportError) throw this.transportError;
  }

  async drain() {
    await this.flush();
    if (this.acked >= this.seq) return;
    await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.ackWaiters.delete(check);
        reject(Error('事件持久化确认超时'));
      }, 15000);
      const check = () => {
        if (this.acked >= this.seq) {
          clearTimeout(timer);
          this.ackWaiters.delete(check);
          resolve();
        }
      };
      this.ackWaiters.add(check);
      check();
    });
  }
}
