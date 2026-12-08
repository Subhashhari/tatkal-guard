// Job DSL (plan M12): one pipeline job, triggered by GitHub push webhooks.
pipelineJob('tatkalguard') {
  description('TatkalGuard: lint -> test -> ML gate -> build -> concurrency gate -> scan -> push -> deploy')
  properties {
    disableConcurrentBuilds()
    pipelineTriggers {
      triggers {
        githubPush()
      }
    }
  }
  parameters {
    stringParam('ML_LABEL_NOISE', '0', 'Label noise for the bot-model gate (0.35 demonstrates the UNSTABLE path)')
  }
  definition {
    cpsScm {
      scm {
        git {
          remote {
            url(System.getenv('TG_REPO_URL') ?: 'https://github.com/OWNER/tatkal-guard.git')
          }
          branch('*/main')
        }
      }
      scriptPath('Jenkinsfile')
      lightweight(true)
    }
  }
}
