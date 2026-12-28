// What a run on Azure needs: a file share for the plan and the results, and a job whose runs each do one part.
// The Container Apps environment is not made here: a student subscription may have only one, so an existing one is used.
param image string
param environmentGroup string
param environmentName string

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: environmentName
  scope: resourceGroup(environmentGroup)
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'roofs${uniqueString(resourceGroup().id)}'
  location: resourceGroup().location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: { minimumTlsVersion: 'TLS1_2', allowBlobPublicAccess: false, supportsHttpsTrafficOnly: true }

  resource files 'fileServices' = {
    name: 'default'
    resource share 'shares' = {
      name: 'roofs'
      properties: { shareQuota: 20 }
    }
  }
}

module mount 'mount.bicep' = {
  name: 'roofs-mount'
  scope: resourceGroup(environmentGroup)
  params: { environmentName: environmentName, storageName: storage.name, shareName: storage::files::share.name, storageGroup: resourceGroup().name }
}

resource job 'Microsoft.App/jobs@2024-03-01' = {
  name: 'roofs'
  location: resourceGroup().location
  properties: {
    environmentId: environment.id
    configuration: {
      triggerType: 'Manual'
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      replicaTimeout: 86400
      replicaRetryLimit: 2
    }
    template: {
      volumes: [{ name: 'share', storageType: 'AzureFile', storageName: mount.outputs.name }]
      containers: [
        {
          name: 'roofs'
          image: image
          // Only when started by hand in the portal. azure.sh gives each run its own part.
          args: ['run', '--share', '/share', '--jobs', '1']
          resources: { cpu: 1, memory: '2Gi' }
          volumeMounts: [{ volumeName: 'share', mountPath: '/share' }]
        }
      ]
    }
  }
}

output storage string = storage.name
