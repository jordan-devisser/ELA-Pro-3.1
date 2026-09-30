import { PublicClientApplication } from "@azure/msal-browser";

export const msalInstance = new PublicClientApplication({
  auth: {
    clientId: "YOUR_CLIENT_ID",
    authority: "TENANT_ID.ciamlogin.com/",
    redirectUri: window.location.origin,
  },
});

// NEED TO FIGURE OUT WHAT THE CLIENT ID AND AUTHORITY SHOULD BE... COULD BE elaproauth, OR TENNANT ID. 

// https://learn.microsoft.com/en-us/entra/identity-platform/tutorial-single-page-app-react-prepare-app?tabs=external-tenant 
// SAYS authority: 'https://Enter_the_Tenant_Subdomain_Here.ciamlogin.com/', // Replace the placeholder with your tenant subdomain 
// but says later on: Enter_the_Tenant_Subdomain_Here and replace it with the Directory (tenant) subdomain. For example, if your tenant primary domain is contoso.onmicrosoft.com, use contoso. If you don't have your tenant name, learn how to read your tenant details.

// Client ID: Enter_the_Application_Id_Here and replace it with the Application (client) ID in the Microsoft Entra admin center. (no further details??)

// DON'T INCLUDE SECRETS? AKA TENANT ID? BUT CLIENT ID IS OKAY?