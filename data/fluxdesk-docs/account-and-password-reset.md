# Account & password reset

## Reset your password

1. Go to the sign-in page at app.fluxdesk.example and click Forgot password?
2. Enter the email address you use to sign in and click Send reset link.
3. Open the email from no-reply@fluxdesk.example and click Reset password.
4. Choose a new password and click Save. You are signed in, and every other session is signed out.

Reset links are valid for 30 minutes and work once. Requesting a new link cancels any earlier one. You can request up to 5 reset emails per hour.

### The reset email has not arrived

- Wait up to 10 minutes and check your spam or junk folder. Some Microsoft 365 and Outlook.com addresses currently receive it late (known issue FD-2276).
- Make sure you entered the address on your Fluxdesk account. For privacy, the page says "If an account exists, we've sent a link" either way.
- Add no-reply@fluxdesk.example to your allowed senders and request a new link.
- If you signed up with Continue with Google or Continue with GitHub, your account has no Fluxdesk password. Sign in with the same button instead.
- If your workspace uses single sign-on (SSO), your password is managed by your company's identity provider. Fluxdesk cannot reset it; contact your IT administrator.

### Password rules

- At least 12 characters.
- Must not appear in known data breaches.
- Must not match any of your last 5 passwords.

## Locked account

After 10 failed sign-in attempts within 15 minutes, the account is locked for 30 minutes. Resetting your password unlocks it straight away.

## Two-factor authentication (2FA)

Turn on 2FA in Profile → Security. You can use an authenticator app or a hardware security key. When you turn it on, Fluxdesk shows 10 recovery codes; each works once. Store them somewhere safe.

Workspace owners on Pro and above can require 2FA for every member in Settings → Security.

### Lost your 2FA device

- If you have a recovery code: on the 2FA step, choose Use a recovery code, sign in, then set up 2FA again on your new device.
- If you have no recovery codes: email support@fluxdesk.example from the address on the account. Removing 2FA requires identity verification and, for members of a workspace, confirmation from the workspace owner. It takes up to 2 business days. Support cannot remove 2FA on the basis of an email alone.

## Change your email address

Open Profile → Email, enter the new address, and confirm the change from both the old and the new inbox. If you no longer have access to the old inbox, contact support; identity verification is required.

## Transfer workspace ownership

Only the current owner can transfer ownership: Settings → Members → … next to a member → Make owner. The new owner must already be an Admin. If the owner has left your company, contact support; we need verification from someone with authority over the workspace, and it takes up to 5 business days.

## Delete your account

Profile → Delete account removes your user account. If you own a workspace, transfer ownership or delete the workspace first. Deleted accounts are purged after 30 days (see Security & data).
