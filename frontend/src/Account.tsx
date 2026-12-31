import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from "react";
import { Link, useNavigate } from "react-router";

import {
  type Account,
  addAccount,
  changePassword,
  DEMO,
  getAccount,
  signIn,
  SIGNED_OUT,
  signOut,
} from "./api";
import { Card, input, Logo, PageHead, panel, primary, smallButton } from "./ui";

const useAccount = () =>
  useQuery({ queryKey: ["account"], queryFn: getAccount, enabled: !DEMO, staleTime: Infinity });

/** Sets who is signed in, and forgets everything that was loaded for the person before. */
function useSetAccount() {
  const client = useQueryClient();
  return (account: Account) => {
    client.removeQueries({ predicate: (query) => query.queryKey[0] !== "account" });
    client.setQueryData(["account"], account);
  };
}

const Loading = ({ children }: { children: ReactNode }) => (
  <main className="grid min-h-screen place-items-center bg-canvas p-6 text-ink">{children}</main>
);

/** Shows the app to people who are signed in. The API checks this again for every request. */
export function AccountGate({ children }: { children: ReactNode }) {
  const account = useAccount();
  const client = useQueryClient();

  useEffect(() => {
    // The session ended while the app was open.
    const ask = () => client.setQueryData(["account"], { name: null, exists: true });
    window.addEventListener(SIGNED_OUT, ask);
    return () => window.removeEventListener(SIGNED_OUT, ask);
  }, [client]);

  if (DEMO) return children;
  if (account.isPending) return <Loading>Loading…</Loading>;
  if (!account.data) {
    return (
      <Loading>
        <div role="alert" className="max-w-sm text-center">
          <p>Reprova cannot be reached. It may still be starting.</p>
          <button type="button" onClick={() => account.refetch()} className={`mt-3 ${smallButton}`}>
            Try again
          </button>
        </div>
      </Loading>
    );
  }
  return account.data.name ? children : <SignInPage first={!account.data.exists} />;
}

function Field({
  label,
  note,
  ...props
}: { label: string; note?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block">
      <span className="font-medium">{label}</span>
      <input required className={`mt-1 block w-full ${input}`} {...props} />
      {note && <span className="mt-1 block text-sm text-muted">{note}</span>}
    </label>
  );
}

const Problem = ({ error }: { error: Error | null }) =>
  error && (
    <p role="alert" className="text-sm text-bad">
      {error.message}
    </p>
  );

const NEW_PASSWORD = { type: "password", autoComplete: "new-password", minLength: 10, maxLength: 200 };
const LENGTH = "At least 10 characters.";

function SignInPage({ first }: { first: boolean }) {
  const setAccount = useSetAccount();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const send = useMutation({
    mutationFn: () => (first ? addAccount(name, password) : signIn(name, password)),
    onSuccess: setAccount,
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    send.mutate();
  };
  return (
    <main className="grid min-h-screen place-items-center bg-canvas px-4 py-10 text-ink">
      <div className="w-full max-w-sm">
        <p className="flex items-center justify-center gap-2.5 text-xl font-bold tracking-tight">
          <Logo className="h-6" />
          Reprova AI
        </p>
        <form onSubmit={submit} className={`mt-6 space-y-4 p-6 ${panel}`}>
          <div>
            <h1 className="text-xl font-semibold">{first ? "Create your account" : "Sign in"}</h1>
            {first && (
              <p className="mt-1 text-sm text-muted">
                It is kept on this computer only. Workspaces and data that are already here become
                yours.
              </p>
            )}
          </div>
          <Field
            label="Name"
            autoComplete="username"
            autoCapitalize="none"
            autoFocus
            maxLength={60}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <Field
            label="Password"
            {...(first ? NEW_PASSWORD : { type: "password", autoComplete: "current-password" })}
            note={first ? LENGTH : undefined}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <Problem error={send.error} />
          <button disabled={send.isPending} className={`w-full ${primary}`}>
            {first ? "Create account" : "Sign in"}
          </button>
        </form>
        {!first && (
          <p className="mt-4 text-center text-sm text-muted">
            No account? Someone who has one can add yours. If you forgot your password, the README
            says how to set a new one.
          </p>
        )}
      </div>
    </main>
  );
}

/** In the header: who is signed in, and the way to the account page. */
export function AccountLink() {
  const name = useAccount().data?.name;
  return name ? (
    <Link
      to="/account"
      className="max-w-24 truncate text-sm font-medium text-band-muted hover:text-band-ink sm:max-w-40"
    >
      <span className="sr-only">Account: </span>
      {name}
    </Link>
  ) : null;
}

function PasswordForm() {
  const [old, setOld] = useState("");
  const [next, setNext] = useState("");
  const save = useMutation({
    mutationFn: () => changePassword(old, next),
    onSuccess: () => {
      setOld("");
      setNext("");
    },
  });
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate();
      }}
      className="max-w-sm space-y-4 p-5"
    >
      <Field
        label="Current password"
        type="password"
        autoComplete="current-password"
        value={old}
        onChange={(event) => setOld(event.target.value)}
      />
      <Field
        label="New password"
        {...NEW_PASSWORD}
        note={LENGTH}
        value={next}
        onChange={(event) => setNext(event.target.value)}
      />
      <Problem error={save.error} />
      <button disabled={save.isPending} className={primary}>
        Change password
      </button>
      {save.isSuccess && (
        <p role="status" className="text-sm text-good">
          Changed. You are signed out on every other device.
        </p>
      )}
    </form>
  );
}

function AddForm() {
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const add = useMutation({
    mutationFn: () => addAccount(name, password),
    onSuccess: () => {
      setName("");
      setPassword("");
    },
  });
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        add.mutate();
      }}
      className="max-w-sm space-y-4 p-5"
    >
      <Field
        label="Their name"
        autoComplete="off"
        autoCapitalize="none"
        maxLength={60}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <Field
        label="A first password"
        {...NEW_PASSWORD}
        note={`${LENGTH} They can change it after signing in.`}
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <Problem error={add.error} />
      <button disabled={add.isPending} className={primary}>
        Add account
      </button>
      {add.isSuccess && (
        <p role="status" className="text-sm text-good">
          Added. They can sign in now.
        </p>
      )}
    </form>
  );
}

export function AccountPage() {
  const name = useAccount().data?.name;
  const setAccount = useSetAccount();
  const navigate = useNavigate();
  const leave = useMutation({
    mutationFn: signOut,
    onSuccess: async () => {
      await navigate("/"); // so that the next person does not start here
      setAccount({ name: null, exists: true });
    },
  });
  return (
    <main className="mx-auto w-full max-w-3xl px-4 pb-16 pt-6 sm:px-6">
      <PageHead title="Your account" note={name && <>Signed in as {name}</>}>
        <button
          type="button"
          onClick={() => leave.mutate()}
          disabled={leave.isPending}
          className={smallButton}
        >
          Sign out
        </button>
      </PageHead>
      <Problem error={leave.error} />
      <Card title="Change your password">
        <PasswordForm />
      </Card>
      <Card
        title="Add someone"
        note="They get their own workspaces, papers and data. Nobody sees what belongs to someone else. The AI key and its daily limit are shared."
      >
        <AddForm />
      </Card>
    </main>
  );
}
