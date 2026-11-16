# Reproducing the ELA Pro Azure deployment

The purpose of this runbook is to provide step-by-step instructions for creating an Azure development environment to host the ELA Pro static web app, FastAPI backend and PostgreSQL database contained in this repository. The resource configurations and naming conventions for a production-ready environment may differ from these recommendations.

Updated as of **16 November 2026**, commit `5e215ee`.

## 1. Scope and fidelity

The environment contains:

- one Azure resource group;
- one Container Apps environment with the Consumption workload profile;
- one Azure Container Registry (ACR);
- one Azure Database for PostgreSQL Flexible Server;
- one Azure Container App for the FastAPI API and its in-process workers;
- one Azure Static Web App for the React/Vite frontend;
- one Microsoft Entra External ID tenant;
- separate Entra app registrations for the frontend and API;
- one Entra sign-up/sign-in user flow;
- GitHub Actions for frontend deployment and API image publishing.

Follow the sections in order. The dependency sequence is:

1. prepare the subscription, repository, names, and resource group;
2. create the Container Apps environment;
3. create ACR and publish the first API image;
4. create/migrate PostgreSQL;
5. create the Entra tenant, registrations, and user flow;
6. create and configure the Container App;
7. create the Static Web App;
8. replace temporary CORS, deploy the frontend, and run end-to-end tests.

This order resolves two dependencies: the Container App needs an image before its real revision is created, and the API's final CORS origin is not known until the Static Web App has a hostname.

## 2. Architecture and deployment boundaries

| Repository area | Azure target | Deployment method |
| --- | --- | --- |
| `apps/web` | Azure Static Web Apps | The checked-in Static Web Apps GitHub Actions workflow builds and deploys the Vite app, triggered by changes in `apps/web`. |
| `services/api` | Azure Container Apps | The checked-in API workflow tests the code and pushes a Docker image to ACR, triggered by changes in `services/api`. An operator then selects that image for the Container App. |
| `database/migrations` | Azure Database for PostgreSQL | A database operator applies SQL migrations manually in filename order. |
| Entra/MSAL settings | Entra External ID and GitHub variables | Portal configuration plus public Vite build variables. |
| Backend secrets | Container App secrets | Values are injected at runtime and are never baked into the image. |

The browser calls the Container App directly. The Static Web App does not contain or proxy a managed Azure Functions API.

The current backend starts three background loops inside the API process:

- grading jobs;
- submission time-outs;
- subscription renewals.

The Container App scales with HTTP traffic, and these workers will often scale to 0 as a result. They are all written with catch-up mechanisms for resuming work after idle periods.

## 3. Target configuration

Use the following settings unless the new team's subscription or security requirements demand a documented change.

| Component | Setting | Value |
| --- | --- | --- |
| Resource group | Region and tags | Australia East; `app=ela-pro`, `environment=dev` |
| Budget | Name, period, amount | `Budget-alert`; monthly; AUD 50 |
| Container Apps environment | Workload profile | `Consumption`; FIPS disabled; public network access |
| ACR | SKU and access | Standard; public access from all networks; RBAC Registry Permissions; admin enabled |
| PostgreSQL | Version and database | Version 18; database `ela-pro-dev` |
| PostgreSQL | Extensions | `citext`, `vector` |
| PostgreSQL | Compute | Burstable `Standard_B1ms`: 1 vCore, 2 GiB |
| PostgreSQL | Storage | Premium SSD, 32 GiB, 120 IOPS, autogrow enabled |
| PostgreSQL | Backup | 7-day retention |
| PostgreSQL | Availability | High availability disabled; system-managed maintenance |
| PostgreSQL | Network | Public access, Azure-services access, port 5432 firewall rules |
| Container App | Ingress | External, HTTPS only, HTTP/1, target port `8000` |
| Container App | Compute | 0.5 CPU, 1 GiB memory |
| Container App | Scale | HTTP rule at 10 concurrent requests; minimum 0, maximum 30; 300-second cooldown; 30-second polling |
| Container App | Revision mode | Single, 100% traffic to the active revision |
| Static Web App | Region and plan | East Asia/Global; Free |
| Entra authority | Tenant type | External tenant, single-tenant applications |

## 4. Prerequisites

1. An Azure subscription with permission to create resources and role assignments.
2. Permission to create an Entra External ID tenant. The account normally needs the **Tenant Creator** role.
3. A GitHub repository containing this code.
4. GitHub Actions enabled for the repository.
5. A private Gemini API key.

All Azure resource operations in this runbook use the Azure portal. No Azure command-line tooling or Cloud Shell access is required.

Before creating resources, select and prepare the subscription:

1. Sign in to the Azure portal.
2. Use the portal search bar to open **Subscriptions**.
3. Select the **Azure for Students** subscription or equivalent.
4. On **Overview**, confirm the subscription status is **Active** and record its display name for use in the creation forms below.
5. Under **Settings**, select **Resource providers**.
6. Search for each of the following provider namespaces, select it, and choose **Register** if its status is not already **Registered**:
   - `Microsoft.App`
   - `Microsoft.ContainerRegistry`
   - `Microsoft.DBforPostgreSQL`
   - `Microsoft.Web`
7. Refresh the list and confirm all four providers show **Registered** before continuing. Registration can take several minutes.

## 5. Choose names before creating resources

Several Azure names must be globally unique. Choose a short lowercase suffix, such as a team abbreviation plus two digits. Do not copy the original global names unless Azure confirms they are available.

| Item | Original name/reference | Suggested new-team pattern |
| --- | --- | --- |
| Resource group | `rg-ela-pro-dev` | Any |
| Container Apps environment | `ela-pro-standard-env` | `ela-pro-standard-env-<suffix>` |
| ACR | redacted | Any |
| PostgreSQL server | redacted | Any |
| PostgreSQL database | redacted | Any |
| Container App | `ela-pro-api-standard` | `ela-pro-api-standard-<suffix>` |
| Static Web App | `ela-pro-web-app` | `ela-pro-web-app-<suffix>` |
| External tenant display name | `Ela Pro` | `Ela Pro <suffix>` |
| External tenant domain | `elaproauth.onmicrosoft.com` | `elaproauth<suffix>.onmicrosoft.com` |
| API app registration | `ela-pro-api` | Any |
| SPA app registration | `ela-pro-web` | Any |
| User flow | `ELAProSignUpSignIn` | Any |

`ela-pro-api` and `ela-pro-web` are app-registration display names, not client-ID values. Azure assigns each registration a UUID; use those UUIDs wherever this guide asks for an Application (client) ID.

The examples below use these placeholders:

```text
<resource-group>
<suffix>
<acr-name>
<postgres-server>
<database-name>
<container-app-name>
<static-web-app-name>
<github-owner>
<github-repository>
```

## 6. Create the resource group

### Azure portal

1. Sign in to the [Azure portal](https://portal.azure.com/).
2. Search for **Resource groups**.
3. Select **Create**.
4. Select the configured subscription.
5. Enter the chosen resource-group name.
6. Set **Region** to **Australia East**.
7. On **Tags**, add:
   - `app = ela-pro`
   - `environment = dev`
8. Select **Review + create**, then **Create**.

## 7. Add a cost budget

This is a recommendation, but not mandatory.

1. Open the new resource group in the Azure portal.
2. Select **Cost Management → Budgets**.
3. Select **Add**.
4. Confirm the scope is the new resource group.
5. Name the budget `Budget-alert`.
6. Set the reset period to **Monthly** and an appropriate **AUD** value.
7. Add actual-cost alerts and email recipients appropriate to the new team. 50%, 80%, and 100% thresholds are sensible defaults.
8. Save the budget.

Budgets notify the team; they do not automatically stop resources.

## 8. Create the Container Apps environment

### Azure portal

1. Search for **Container Apps Environments**.
2. Select **Create**.
3. Select the new subscription and resource group.
4. Enter `ela-pro-standard-env-<suffix>`.
5. Set **Region** to **Australia East**.
6. Select the environment option that provides the **Consumption** workload profile. Keep the profile name and type as `Consumption` and leave FIPS disabled.
7. Set **Public network access** to **Enabled**.
8. Leave zone redundancy disabled.
9. Do not attach a virtual network or subnet.
10. Do not add custom DNS, certificates, or Dapr components.
11. Do not create or select a Log Analytics workspace; leave the log destination at its no-workspace/default option.
12. Select **Review + create**, then **Create**.

Wait until the provisioning state is **Succeeded**.

## 9. Create Azure Container Registry

The checked-in backend workflow and the original Container App use ACR registry credentials. To reproduce that configuration without code changes, enable the registry admin account.

### Azure portal

1. Search for **Container registries**.
2. Select **Create**.
3. Select the new subscription and resource group.
4. Enter a globally unique name.
5. Set **Location** to **Australia East**.
6. Set **SKU** to **Standard**.
7. Leave public network access enabled from **All networks** and do not configure a private endpoint.
8. Leave the permissions mode as **RBAC Registry Permissions**.
9. Select **Review + create**, then **Create**.
10. Open the registry and select **Access keys**.
11. Enable **Admin user**.
12. Store the generated username and both configured passwords in the team's password manager. Use one password for GitHub and the other for the Container App so either integration can be rotated independently. Never put either password in documentation.

## 10. Configure GitHub to build the API image

The current workflow is at `.github/workflows/api-build-test-deploy.yml`. It runs the API test suite and builds the image from `services/api/Dockerfile`. It pushes images but does not create/update a Container App.

1. In the new team's GitHub repository, open **Settings → Secrets and variables → Actions**.
2. Add repository variable:

   | Variable | Value |
   | --- | --- |
   | `ACR_LOGIN_SERVER` | `<acr-name>.azurecr.io` |

3. Add repository secrets:

   | Secret | Value |
   | --- | --- |
   | `ACR_USERNAME` | ACR admin username from **Access keys** |
   | `ACR_PASSWORD` | One ACR admin password from **Access keys** |

4. Open **Actions → API Build+Test+Push Image**.
5. Select **Run workflow** on branch `main`.
6. Wait for the `test` and `docker-image` jobs to pass.
7. Copy the immutable image name from the job summary:

   ```text
   <acr-name>.azurecr.io/ela-pro-api:<full-git-sha>
   ```

8. In ACR, open **Repositories → ela-pro-api** and confirm both the commit SHA and `latest` tags exist.

Use the commit-SHA tag for the Container App. Do not deploy `latest`, because it changes and is not a reliable rollback target.

If the workflow fails before the image push, verify the three GitHub names above and confirm the ACR admin user remains enabled.

## 11. Create PostgreSQL Flexible Server

### 11.1 Create the server in the Azure portal

1. Search for **Azure Database for PostgreSQL flexible servers**.
2. Select **Create**.
3. Select the new subscription and resource group.
4. Enter a globally unique server name.
5. Set **Region** to **Australia East**.
6. Choose **PostgreSQL 18**.
7. Select the **Development** workload profile.
8. Configure compute:
   - Tier: **Burstable**
   - SKU: **Standard_B1ms**
   - vCores: **1**
   - Memory: **2 GiB**
   - Maximum IOPS shown for the compute selection: **640**
   - High availability: **Disabled**
9. Configure storage:
   - Type: **Premium SSD**
   - Size: **32 GiB**
   - Performance: the displayed 120 IOPS tier
   - Storage autogrow: **Enabled**
10. Configure backup:
    - Retention: **7 days**
11. Select **PostgreSQL authentication**.
12. Choose an administrator username that is not `postgres`, `admin`, or a team member's personal name.
13. Generate a strong unique password and store it in a password manager.
14. Select **Public access (allowed IP addresses)** for networking.
15. Add the current database operator's public IP address.
16. Add a firewall rule for each developer who needs direct database access. Each rule should contain only that developer's current public IPv4 address and port 5432 access.
17. Leave private endpoints/VNet integration unconfigured.
18. Leave TLS/security parameters at their Azure defaults.
19. Select **System managed schedule** for the maintenance window.
20. Select **Review + create**, then **Create**.

### 11.2 Create the application database

1. Open the new PostgreSQL server.
2. Select **Databases**.
3. Select **Add**.
4. Enter `ela-pro-dev`.
5. Save.

Do not run the application against the default `postgres` maintenance database.

### 11.3 Allow required extensions

1. In the PostgreSQL server, open **Server parameters**.
2. Search for `azure.extensions`.
3. Add/enable:
   - `CITEXT`
   - `VECTOR`
4. Save and wait for the server deployment to finish.

Azure calls the pgvector extension `vector`. Migration `0001` creates both `citext` and `vector` inside the database.

### 11.4 Construct connection strings

Record the following non-secret connection details for pgAdmin:

```text
Host: <postgres-server>.postgres.database.azure.com
Port: 5432
Maintenance database: <name>
Username: <admin>
SSL mode: Require
```

The API uses this SQLAlchemy URL:

```text
SQLAlchemy API URL:
postgresql+psycopg2://<admin>:<url-encoded-password>@<postgres-server>.postgres.database.azure.com:5432/<name>?sslmode=require
```

URL-encode reserved characters in the username/password. Store the SQLAlchemy URL in the password manager; it becomes the Container App's `database-url` secret.

## 12. Apply the database migrations

Migrations are deliberately manual and must run before the first API deployment. The current set is `0001_initial_schema.sql` through `0010_extra_review_purchases.sql`. Apply them through the pgAdmin graphical Query Tool.

The following process is only for a new, empty database:

1. Open pgAdmin 4.
2. In the object browser, select **Servers → Register → Server**.
3. On **General**, enter a descriptive name such as `ELA Pro Azure dev`.
4. On **Connection**, enter the host, port, maintenance database, and administrator username recorded in section 11.4.
5. Enter the PostgreSQL administrator password from the team's password manager.
6. On **SSL**, set **SSL mode** to **Require**, then save the server connection.
7. Expand the server and confirm the database is visible.
8. In GitHub, open the repository's `database/migrations` directory. Work from the oldest numbered file to the newest; never sort by the browser's modified date.
9. For each migration, beginning with `0001_initial_schema.sql`:
   1. Open the file in GitHub and use **Download raw file** to save it locally.
   2. In pgAdmin, right-click the database and select **Query Tool**.
   3. Use **Open File** to load that single migration.
   4. Select **Execute script**.
   5. Confirm the **Messages** panel reports success before opening the next file. Stop immediately if any statement fails; do not continue with later migrations.
   6. Record the successful filename and the repository commit SHA used for the deployment.

For later releases:

- never edit an already-applied migration;
- apply only new files in numeric order;
- record the migration filename and repository commit SHA;
- take a restorable backup or confirm point-in-time restore before destructive changes;

The local `dev/local/migrate.py` helper is not used for the cloud deployment because it contains container-specific `/workspace` paths.

## 13. Prepare clean application data

The migrations create schema, lookup rows, countries, and subscription plans. They do not create usable writing tasks, exemplars, or an administrator.

Use a clean shared environment and import reviewed task/exemplar data separately.

1. Do not run `database/scripts/seed_dev.py`. It requires local command-line tooling, truncates seeded tables, and loads synthetic users and historical jobs.
2. Complete the administrator bootstrap in section 16 through pgAdmin's Query Tool.
3. After the application is deployed, use its administrator and teacher interfaces to create approved content where those interfaces support it.
4. For any bulk import, create and review a separate browser-accessible import process before student testing.

## 14. Create the Entra External ID tenant

The identity tenant is separate from the Azure resource group, although Azure may ask for subscription/resource-group details while creating it.

1. Open the [Microsoft Entra admin center](https://entra.microsoft.com/).
2. Go to **Entra ID → Overview → Manage tenants**.
3. Select **Create**.
4. Select **External**, then **Continue**.
5. Choose an Azure subscription-backed tenant rather than a temporary trial if offered.
6. Enter:
   - Organization/display name: `Ela Pro <suffix>`
   - Initial domain: `elaproauth<suffix>.onmicrosoft.com`
   - Country/region: Australia
7. Select the new subscription and resource group if prompted for billing linkage.
8. Review and create the tenant.
9. Switch into the new external tenant using the tenant switcher.
10. Record the directory/tenant ID and tenant subdomain.

The frontend authority will normally be:

```text
https://elaproauth<suffix>.ciamlogin.com/
```

## 15. Register the API and frontend applications

### 15.1 API registration: `ela-pro-api`

1. In the external tenant, go to **App registrations → New registration**.
2. Name it `ela-pro-api`.
3. Select **Accounts in this organizational directory only**. Its manifest `signInAudience` should be `AzureADMyOrg`.
4. Leave the redirect URI blank.
5. Register the application.
6. Record its **Application (client) ID**.
7. Open **Expose an API**.
8. Set the Application ID URI to the default:

   ```text
   api://<api-client-id>
   ```

9. Select **Add a scope** and configure:
   - Scope name: `access_as_user`
   - Who can consent: **Admins only**
   - Admin display name: `Access ELA Pro API`
   - Admin description: `Allows the app to access the ELA Pro API on behalf of the signed-in user.`
   - State: Enabled
10. Save the scope.
11. Do not define any application roles; the application stores its roles in PostgreSQL.

The frontend scope becomes:

```text
api://<api-client-id>/access_as_user
```

The Application ID URI itself is `api://<api-client-id>`; `access_as_user` is appended only when referring to the scope.

### 15.2 SPA registration: `ela-pro-web`

1. Go to **App registrations → New registration**.
2. Name it `ela-pro-web`.
3. Select **Accounts in this organizational directory only**. Its manifest `signInAudience` should be `AzureADMyOrg`.
4. Register the application. The production SPA redirect URI is added after the Static Web App supplies its hostname.
5. Record its **Application (client) ID**.
6. Open **Authentication** and add the **Single-page application** platform if it is not already present.
7. Confirm both implicit grant checkboxes are disabled. MSAL uses authorization code with PKCE.
8. Open **API permissions → Add a permission → My APIs**.
9. Select `ela-pro-api`, select delegated permission `access_as_user`, and add it.
10. Under **Microsoft Graph → Delegated permissions**, add or confirm `email`, `openid`, `profile`, and `User.Read`.
111. Grant admin consent for the API scope and Graph permissions.

The deployed redirect URI is added after the Static Web App is created.

### 15.3 Create the user flow

1. Go to **External Identities → User flows**.
2. Select **New user flow**.
3. Choose **Sign up and sign in**.
4. Name it `ELAProSignUpSignIn`.
5. Select **Email with password** as the identity provider.
6. Enable password recovery.
7. Under attributes to collect/return, include **Display Name**, **Email Address**, **Given Name**, and **Surname**. Make Email Address, Given Name, and Surname mandatory.
8. Create the user flow.
9. Open the flow and select **Applications → Add application**.
10. Add `ela-pro-web`.

The API rejects a first-time user if the access token is missing `email`, `given_name`, or `family_name`/`surname`.

### 15.4 Record issuer and JWKS values

Open the tenant's OpenID configuration document:

```text
https://elaproauth<suffix>.ciamlogin.com/<tenant-id>/v2.0/.well-known/openid-configuration
```

Record:

- `issuer` → `ENTRA_ISSUER`
- `jwks_uri` → `ENTRA_JWKS_URL`

Set `ENTRA_API_AUDIENCE` to the exact `aud` in a real access token issued for the API. It is commonly the API client ID.

## 16. Bootstrap the first administrator

The API automatically creates new students. It never allows a public user to self-promote to teacher or administrator.

After migrations, insert a row into the `users` table for one administrator whose email exactly matches the Entra account that will perform the first admin login. On that person's first authenticated API request, the backend links their Microsoft `oid`/`sub` to this local row. Once the Admin UI works, use it to pre-register every additional teacher or administrator instead of inserting them directly with SQL.

## 17. Create the Container App

The backend image must already exist in ACR from section 10. Create the Azure resource with a temporary public image so the required secrets can be added before the API starts. Then replace it with the real SHA-tagged image and registry credentials. The temporary image is not part of the final configuration.

The image tag field should point to `<acr-name>.azurecr.io/ela-pro-api:<full-git-sha>`, while Azure assigns the revision name `ela-pro-api-standard--latest`.

### 17.1 Create the app with a temporary container

1. In the Azure portal, search for **Container Apps**.
2. Select **Create → Container App**.
3. Select the new subscription and resource group.
4. Enter `ela-pro-api-standard-<suffix>`.
5. Select the existing Container Apps environment `ela-pro-standard-env-<suffix>` and its **Consumption** workload profile.
6. On the container/image step, select a public registry and enter:
   - Image: `mcr.microsoft.com/k8se/quickstart:latest`
   - CPU: 0.5
   - Memory: 1 GiB
7. Enable ingress:
   - Ingress: External
   - Insecure connections: Disabled
   - Target port: `80` for this temporary container only
   - Transport: Auto for this temporary container only
   - Client certificate mode: Ignore
8. Select **Single** revision mode. The active revision receives 100% of traffic.
9. Configure scaling:
   - Minimum replicas: **0**
   - Maximum replicas: **30**
   - Rule name: `http-scaler`
   - Rule type: HTTP scaling
   - Concurrent requests: **10**
   - Cooldown period: **300 seconds**
   - Polling interval: **30 seconds**
10. Select **Review + create**, then **Create**.

Because the API also hosts background loops for worker processes, a minimum of zero means scheduled work runs only while an HTTP-scaled replica is active. These workers are written with an understanding that long periods of downtime are likely, and will catchup on pending work when restarted.

### 17.2 Add Container App secrets

Open **Secrets** and add:

| Secret name | Value |
| --- | --- |
| `cors-origins` | `[]` temporarily; replace it after the Static Web App is created. Always formatted as a list |
| `database-url` | SQLAlchemy connection URL from section 11.4 |
| `entra-api-audience` | API Application (client) ID, verified against a real access token's `aud` claim |
| `entra-issuer` | Exact `issuer` from the tenant |
| `entra-jwks-url` | Exact `jwks_uri` from the tenant |
| `entra-required-scope` | `access_as_user` |
| `gemini-api-key` | Gemini API key |

Secret names are lowercase. Never paste these values into GitHub variables, frontend settings, screenshots, or documentation.

When the registry credentials are added in the next step, the portal also creates a secret named similar to `reg-pswd-<generated-suffix>` for the ACR password. Leave it in place while registry credentials are in use.

### 17.3 Configure runtime environment variables

1. Open **Revisions and replicas** or **Containers** and select **Create and deploy new revision**.
2. Edit the main container and select the private registry image:
   - Registry login server: `<acr-name>.azurecr.io`
   - Authentication: registry credentials
   - Username: the ACR admin username
   - Password: the ACR admin password reserved for the Container App
   - Image: `<acr-name>.azurecr.io/ela-pro-api:<full-git-sha>`
3. Keep CPU at 0.5 and memory at 1 GiB.
4. Add environment variables using **Secret reference** as the source; the values below are secret names, not literal text:

   | Environment variable | Value |
   | --- | --- |
   | `DATABASE_URL` | `database-url` |
   | `GEMINI_API_KEY` | `gemini-api-key` |
   | `ENTRA_ISSUER` | `entra-issuer` |
   | `ENTRA_JWKS_URL` | `entra-jwks-url` |
   | `ENTRA_API_AUDIENCE` | `entra-api-audience` |
   | `ENTRA_REQUIRED_SCOPE` | `entra-required-scope` |
   | `CORS_ORIGINS` | `cors-origins` |

5. Change ingress to external HTTPS-only, **HTTP/1**, and target port **8000**.
6. Confirm Single revision mode, min/max 0/30, and the `http-scaler` rule still match section 17.1.
7. Save/create the revision and direct 100% of traffic to it.

The settings class requires `DATABASE_URL`, all three required Entra validation values, and `GEMINI_API_KEY`. A missing or malformed value stops the process during startup.

### 17.4 Verify the API

To mirror the original firewall list, open the Container App's **Networking** page and record its outbound IP address or addresses. In PostgreSQL **Networking**, add a narrowly scoped firewall rule for each address on port 5432.

Copy the application URL from Container App Overview. It will resemble:

```text
https://<container-app-generated-hostname>.<region>.azurecontainerapps.io
```

Open these two URLs directly in a browser:

```text
https://<container-app-fqdn>/api/v1/health
https://<container-app-fqdn>/api/v1/health/ready
```

Expected:

```json
{"status":"ok"}
{"status":"ready","database":"ok"}
```

If readiness returns 503, check the PostgreSQL firewall, URL encoding, SSL mode, database name, and credentials.

## 18. Create the Static Web App

The new resource must deploy `apps/web` with no managed API and output folder `dist`.

### 18.1 Create the resource

1. Search the Azure portal for **Static Web Apps**.
2. Select **Create**.
3. Select the new subscription and resource group.
4. Enter `ela-pro-web-app-<suffix>`.
5. Set plan to **Free**.
6. Select **East Asia** as the hosting region if offered.
7. Select **GitHub** as the deployment source:
   - authorize Azure Static Web Apps for the new team's GitHub account/organization;
   - select the forked repository;
   - select branch `main`;
   - choose build preset **Custom**;
   - app location: `apps/web`;
   - API location: blank;
   - output location: `dist`.
8. Select **Review + create**, then **Create**.
9. Copy the automatically assigned default hostname from Overview.
10. Leave custom domains and linked APIs unconfigured.
11. If the portal exposes built-in authorization role management, leave it in **Simple** mode. The application itself signs users in through MSAL and the external tenant.

If Azure committed a new workflow into the fork, do not leave two frontend deployment workflows active. Keep the repository's existing workflow after configuring it below, then remove the duplicate Azure-generated workflow in a reviewed commit.

### 18.2 Configure the deployment token

1. In the Static Web App, select **Manage deployment token**.
2. Copy the token directly into GitHub as a repository secret named:

   ```text
   AZURE_STATIC_WEB_APPS_API_TOKEN_RED_GRASS_08C306E00
   ```

The old-looking suffix is only the secret name referenced by the checked-in workflow. Upon renaming this token with the new suffix, ensure that the reference in the GitHub Actions workflow is also updated. This deployment token is a GitHub Actions **secret**. Do not save it as a variable or expose it in a workflow log.

### 18.3 Finish the Entra SPA configuration

In the external tenant, open `ela-pro-web → Authentication` and add:

```text
Redirect URI (SPA): https://<static-web-app-host>/auth/callback
```

Leave the front-channel logout URL blank, keep the implicit-flow checkboxes off, and confirm `ela-pro-web` remains assigned to `ELAProSignUpSignIn`.

### 18.4 Configure frontend GitHub variables

Under **GitHub repository → Settings → Secrets and variables → Actions → Variables**, add:

| Variable | Value |
| --- | --- |
| `VITE_API_BASE_URL` | Container App origin, for example `https://<api-host>`; no `/api/v1` and no trailing slash |
| `VITE_API_MODE` | `live` |
| `VITE_ENTRA_CLIENT_ID` | Application (client) ID UUID copied from the `ela-pro-web` registration |
| `VITE_ENTRA_AUTHORITY` | `https://elaproauth<suffix>.ciamlogin.com/` |
| `VITE_ENTRA_REDIRECT_URI` | `https://<static-web-app-host>/auth/callback` |
| `VITE_ENTRA_API_SCOPE` | `api://<api-client-id>/access_as_user` |

Every `VITE_*` value becomes public browser JavaScript. Do not store the database URL, Gemini key, ACR password, or any backend secret in a `VITE_*` variable.

### 18.5 Replace temporary CORS configuration

Return to the Container App and update the value of the `cors-origins` secret:

```text
CORS_ORIGINS=["https://<static-web-app-host>"]
```

This must be a valid JSON array, not a comma-separated string. Use the origin only—no path and no trailing slash. Save the secret, then restart the active revision or create a new revision so the running process reads the new value. Wait for it to become ready.

### 18.6 Deploy the frontend

1. Open **GitHub Actions → Azure Static Web Apps CI/CD**.
2. Select **Run workflow** on `main`.
3. Wait for **Build and Deploy Job** to succeed.
4. Open the Static Web App URL.
5. Refresh a deep link such as `/auth/callback` to confirm `staticwebapp.config.json` provides the SPA navigation fallback.
6. In browser developer tools, confirm requests go to the new Container App origin.

The frontend variables are build-time values. Any later variable change requires another frontend workflow run.

## 19. Routine deployment after reproduction

### Backend

1. Merge reviewed API changes to `main`.
2. Wait for **API Build+Test+Push Image** to pass.
3. Copy the commit-SHA image from its summary.
4. In **Container Apps**, find **Revisions and replicas → Create new revision**.
5. On the **Container** tab, select the API container and change only its image tag to the full Git commit SHA from the workflow. Do not choose `latest`.
6. Select **Create**. In Single revision mode, Azure keeps the existing revision active until the new revision becomes ready, then directs 100% of traffic to it.

### Frontend

Merges that change `apps/web/**` or the frontend workflow trigger an automatic deployment from `main`. A manual run is also available. When a `VITE_*` variable changes, manually run the workflow to compile the new value into the bundle.

### Database

Apply new numbered migrations through pgAdmin's graphical Query Tool before deploying code that requires them. Do not re-run the whole migration set against an existing database.
