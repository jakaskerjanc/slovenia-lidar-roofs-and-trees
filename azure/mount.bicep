// Lets the jobs of an environment use the file share. This is the only thing added to an environment that others use too.
param environmentName string
param storageName string
param shareName string
param storageGroup string

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageName
  scope: resourceGroup(storageGroup)
}

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' existing = { name: environmentName }

resource mount 'Microsoft.App/managedEnvironments/storages@2024-03-01' = {
  parent: environment
  name: 'roofs'
  properties: {
    azureFile: { accountName: storageName, accountKey: storage.listKeys().keys[0].value, shareName: shareName, accessMode: 'ReadWrite' }
  }
}

output name string = mount.name
