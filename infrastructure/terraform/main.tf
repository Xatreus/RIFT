terraform {
  required_version = ">= 1.8, < 2.0"
  required_providers {
    helm = {
      source  = "hashicorp/helm"
      version = "2.17.0"
    }
  }
}

variable "image" { type = string }
variable "context" { type = string }
variable "namespace" {
  type    = string
  default = "rift"
}
provider "helm" {
  kubernetes {
    config_path    = pathexpand("~/.kube/config")
    config_context = var.context
  }
}

resource "helm_release" "rift" {
  name      = "rift"
  namespace = var.namespace
  chart     = "${path.module}/../helm"
  atomic    = true
  wait      = true
  set {
    name  = "image"
    value = var.image
  }
}
