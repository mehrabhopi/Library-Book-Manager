(function () {
    'use strict';

    const app = angular.module('libraryApp');

    app.controller('LoginController', [
        '$location', 'currentUser', 'SessionService', 'Api',
        function ($location, currentUser, SessionService, Api) {
            const vm = this;
            vm.credentials = { username: '', password: '' };

            if (currentUser) {
                $location.path('/books').replace();
                return;
            }

            vm.submit = function (form) {
                if (form.$invalid || vm.saving) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                SessionService.signIn(vm.credentials).then(function () {
                    $location.path(SessionService.takeDestination() || '/books').search({}).replace();
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not sign in. Please try again.');
                }).finally(function () {
                    vm.saving = false;
                });
            };
        }
    ]);

    app.controller('AccountController', [
        'currentUser', 'SessionService', 'Api', 'roleLabels',
        function (currentUser, SessionService, Api, roleLabels) {
            const vm = this;
            vm.user = currentUser;
            vm.roleLabel = roleLabels[currentUser.role];
            vm.passwords = {};

            vm.submit = function (form) {
                if (form.$invalid || vm.saving || vm.passwords.new_password !== vm.passwords.confirm) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                vm.notice = '';
                SessionService.changePassword({
                    current_password: vm.passwords.current_password,
                    new_password: vm.passwords.new_password
                }).then(function () {
                    vm.passwords = {};
                    form.$setPristine();
                    form.$setUntouched();
                    vm.notice = 'Password changed.';
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not change the password.');
                }).finally(function () {
                    vm.saving = false;
                });
            };
        }
    ]);
}());
