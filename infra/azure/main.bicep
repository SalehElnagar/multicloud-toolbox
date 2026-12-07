targetScope = 'resourceGroup'

@description('Globally unique 3–24 character storage account name using lowercase letters and digits.')
@minLength(3)
@maxLength(24)
param storageAccountName string

@description('Exact case-sensitive GitHub OIDC repository identifier, OWNER@OWNER_ID/REPO@REPO_ID for immutable claims.')
@minLength(3)
param githubOidcRepository string

@description('Approved public IPv4 addresses or CIDRs. With an empty list, use a separately provisioned Blob private endpoint and private DNS.')
param allowedPublicIps string[] = []

param location string = resourceGroup().location
param identityName string = 'multicloud-toolbox-terraform-state'

var blobDataContributorId = subscriptionResourceId(
  'Microsoft.Authorization/roleDefinitions',
  'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
)

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    allowCrossTenantReplication: false
    allowSharedKeyAccess: false
    defaultToOAuthAuthentication: true
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: empty(allowedPublicIps) ? 'Disabled' : 'Enabled'
    networkAcls: {
      bypass: 'None'
      defaultAction: 'Deny'
      ipRules: [for address in allowedPublicIps: {
        action: 'Allow'
        value: address
      }]
    }
  }
}

resource blob 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    isVersioningEnabled: true
    deleteRetentionPolicy: {
      enabled: true
      days: 14
    }
    containerDeleteRetentionPolicy: {
      enabled: true
      days: 14
    }
  }
}

resource state 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blob
  name: 'tfstate'
  properties: {
    publicAccess: 'None'
  }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
  location: location
}

resource federation 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: identity
  name: 'github-terraform-state'
  properties: {
    issuer: 'https://token.actions.githubusercontent.com'
    audiences: ['api://AzureADTokenExchange']
    subject: 'repo:${githubOidcRepository}:environment:terraform-state'
  }
}

resource stateAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(state.id, identity.id, blobDataContributorId)
  scope: state
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: blobDataContributorId
  }
}

output storageName string = storage.name
output containerName string = state.name
output containerResourceId string = state.id
output clientId string = identity.properties.clientId
output tenantId string = tenant().tenantId
