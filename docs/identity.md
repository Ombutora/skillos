# Company sign-in: SSO and SCIM provisioning

SkillOS supports OpenID Connect single sign-on and SCIM 2.0 provisioning per organization. An
organization admin sets both up under **Administration → Single sign-on & provisioning**.

## Single sign-on (OIDC)

Works with Microsoft Entra ID (Azure AD), Okta, Google Workspace, Auth0, Ping, OneLogin, Keycloak
and other OpenID Connect providers. SkillOS uses the authorization code flow with PKCE, checks
the ID token's signature, issuer, audience, expiry and nonce, and keeps tokens out of URLs.

### 1. Register SkillOS with your identity provider

Create a **web application** with:

- **Redirect URI**: shown on the SkillOS settings page, `https://<your SkillOS>/api/v1/auth/sso/callback`
- **Scopes**: `openid email profile`
- To map roles from groups, include a groups claim in the ID token.

Provider notes:

| Provider | Issuer URL | Notes |
|---|---|---|
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant-id>/v2.0` | App registrations → New registration → Web platform. Create a client secret under *Certificates & secrets*. For roles, add a *groups claim* (Token configuration); values are group object IDs. |
| Okta | `https://<your-org>.okta.com` | Applications → Create App Integration → OIDC → Web Application. For roles, add a `groups` claim to the ID token with a filter. |
| Google Workspace | `https://accounts.google.com` | Google Cloud console → Credentials → OAuth client ID (Web). Google doesn't send groups: use the default role and change roles under People. |
| Auth0 | `https://<tenant>.auth0.com/` | Regular Web Application. |

### 2. Configure SkillOS

| Field | Meaning |
|---|---|
| Issuer URL, client ID, client secret | From step 1. The issuer is checked when you save. The secret is stored encrypted and never shown again. |
| Company email domains | Only these domains can sign in through SSO, e.g. `acme.com`. Also lets people find your SSO by typing their work email. |
| Role for new people | Role given to accounts created at first sign-in. |
| Roles from groups | Claim name (e.g. `groups`) and the values that make someone an admin or expert. Checked at every sign-in, so removing someone from a group demotes them at their next sign-in. |
| Create an account at first sign-in | Just-in-time provisioning. Turn off if SCIM creates accounts. |
| Require single sign-on | Refuses password sign-in for everyone except admins, who keep it as a backup if the identity provider is down. Protect admin passwords accordingly. |

People sign in with **Sign in with SSO** on the sign-in page, or via the direct link shown in the
settings (`/api/v1/auth/sso/<org-id>/start`), which you can add to your intranet or app launcher.

Every SSO sign-in, failure and refusal (wrong domain, unverified email, no account) is recorded
in the audit log with the reason.

## SCIM 2.0 provisioning

Lets your identity provider create, update and deactivate SkillOS accounts. Deactivating someone
there signs them out of SkillOS immediately.

1. In SkillOS, create a token under **User provisioning (SCIM 2.0)**. Copy it; it's shown once.
2. In your identity provider, add SCIM provisioning with:
   - **Base URL**: `https://<your SkillOS>/scim/v2`
   - **Authentication**: HTTP header / bearer token, the token from step 1
   - **Unique identifier**: `userName` (the person's email)
3. Enable create, update and deactivate.

Supported: `GET/POST /Users`, `GET/PUT/PATCH/DELETE /Users/{id}`, filters `userName eq`,
`externalId eq` and `emails eq`, `/ServiceProviderConfig`, `/ResourceTypes`, `/Schemas`.
Entra ID's string booleans and capitalized operations are accepted. Groups are not provisioned;
set roles with the `roles` attribute (value `admin`, `expert` or `learner`) or with SSO group
mapping. `DELETE` deactivates instead of erasing.

Revoke a token at any time; provisioning that uses it stops at once. Token creation, revocation
and every change it makes are audited.

## Other controls for admins

- **People**: change roles, deactivate and reactivate, sign someone out of every device, unlock an
  account locked after repeated failed sign-ins. The last active admin can't be removed.
- **Audit log**: filter by event type and date; download as CSV or JSON Lines.
- **Your account** (every user): see devices you're signed in on, sign one or all out, change
  your password.
