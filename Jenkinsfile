// TatkalGuard CI/CD (plan §8.2). Every stage calls a script in scripts/ci/ so the same steps
// run locally. Triggered by the GitHub push webhook (job defined in infra/jenkins/jobs.groovy).
pipeline {
  agent any

  options {
    timeout(time: 60, unit: 'MINUTES')
    timestamps()
    disableConcurrentBuilds()
    buildDiscarder(logRotator(numToKeepStr: '20'))
  }

  parameters {
    string(name: 'ML_LABEL_NOISE', defaultValue: '0',
           description: 'Label noise for the bot-model gate (0.35 demonstrates the UNSTABLE path)')
  }

  stages {
    stage('Setup') {
      steps {
        script {
          env.GIT_SHA = sh(script: 'git rev-parse --short HEAD', returnStdout: true).trim()
          env.ON_MAIN = (env.GIT_BRANCH in ['main', 'origin/main']) ? 'true' : 'false'
          env.MODEL_STATUS = 'candidate'
          env.MODEL_TAG = env.GIT_SHA
        }
        sh 'bash scripts/ci/setup.sh'
      }
    }

    stage('Static analysis') {
      parallel {
        stage('Lint') { steps { sh 'bash scripts/ci/lint.sh' } }
        stage('Type check') { steps { sh 'bash scripts/ci/typecheck.sh' } }
        stage('Infra lint') { steps { sh 'bash scripts/ci/infra-lint.sh' } }
        stage('Secret scan') { steps { sh 'bash scripts/ci/secrets-scan.sh' } }
      }
    }

    stage('Unit tests') {
      steps { sh 'bash scripts/ci/unit.sh' }
    }

    stage('ML train & gate') {
      steps {
        script {
          // §2.6: 0 = candidate; 2 = gate failed -> keep the champion, build UNSTABLE; else fail.
          // Build parameters are exported as environment variables (ML_LABEL_NOISE).
          def rc = sh(script: 'bash scripts/ci/ml.sh', returnStatus: true)
          if (rc == 0) {
            env.MODEL_STATUS = 'candidate'
            env.MODEL_TAG = env.GIT_SHA
          } else if (rc == 2) {
            unstable('Model gate failed: keeping champion model')
            env.MODEL_STATUS = 'rejected'
            env.MODEL_TAG = sh(script: 'bash scripts/ci/model-resolve.sh', returnStdout: true).trim()
          } else {
            error("ML pipeline error (exit ${rc})")
          }
          echo "model: status=${env.MODEL_STATUS} tag=${env.MODEL_TAG}"
        }
      }
    }

    stage('Build images') {
      steps { sh 'bash scripts/ci/build.sh' }
    }

    stage('Integration') {
      steps { sh 'bash scripts/ci/integration.sh' }
    }

    stage('E2E + Concurrency gate') {
      steps {
        sh 'bash scripts/ci/e2e.sh'
        sh 'bash scripts/ci/concurrency-gate.sh'
      }
    }

    stage('Image scan') {
      steps { sh 'bash scripts/ci/trivy.sh' }
    }

    stage('Push') {
      when { expression { env.ON_MAIN == 'true' } }
      steps {
        withCredentials([
          string(credentialsId: 'vault-role-id', variable: 'VAULT_ROLE_ID'),
          string(credentialsId: 'vault-secret-id', variable: 'VAULT_SECRET_ID'),
        ]) {
          sh 'bash scripts/ci/push.sh'
        }
      }
    }

    stage('Deploy') {
      when { expression { env.ON_MAIN == 'true' } }
      steps {
        script { env.DEPLOY_STARTED = 'true' }
        withCredentials([
          string(credentialsId: 'vault-role-id', variable: 'VAULT_ROLE_ID'),
          string(credentialsId: 'vault-secret-id', variable: 'VAULT_SECRET_ID'),
        ]) {
          sh 'bash scripts/ci/deploy-zero-downtime.sh'
        }
      }
    }

    stage('Verify release') {
      when { expression { env.ON_MAIN == 'true' } }
      steps {
        sh 'bash scripts/ci/verify.sh'
        script { env.RELEASE_VERIFIED = 'true' }
      }
    }
  }

  post {
    always {
      junit(allowEmptyResults: true, testResults: 'reports/*.xml')
      recordCoverage(tools: [[parser: 'COBERTURA', pattern: 'reports/coverage.xml']],
                     sourceCodeRetention: 'NEVER')
      archiveArtifacts(allowEmptyArchive: true, artifacts: 'reports/**, ml/artifacts/*.json')
      sh 'bash scripts/ci/cleanup.sh'
    }
    // Plan M16: a failed build that already started deploying rolls back automatically.
    failure {
      script {
        if (env.DEPLOY_STARTED == 'true') {
          withCredentials([
            string(credentialsId: 'vault-role-id', variable: 'VAULT_ROLE_ID'),
            string(credentialsId: 'vault-secret-id', variable: 'VAULT_SECRET_ID'),
          ]) {
            sh 'bash scripts/ci/rollback.sh'
          }
        }
      }
    }
    // Verified releases log release_deployed and promote (or reject) the model. UNSTABLE means
    // the model gate failed: the app was still deployed and verified with the champion model.
    success {
      script {
        if (env.RELEASE_VERIFIED == 'true') { sh 'bash scripts/ci/release-done.sh' }
      }
    }
    unstable {
      script {
        if (env.RELEASE_VERIFIED == 'true') { sh 'bash scripts/ci/release-done.sh' }
      }
    }
  }
}
