(function () {
    'use strict';

    const app = angular.module('libraryApp');

    app.controller('UsersController', ['UserService', 'Api', 'Notice', 'roleLabels', function (UserService, Api, Notice, roleLabels) {
        const vm = this;
        let profiles = [];
        vm.roleLabels = roleLabels;
        vm.search = '';
        vm.visible = [];
        vm.notice = Notice.take('users');

        vm.filter = function () {
            const query = (vm.search || '').trim().toLocaleLowerCase();
            vm.visible = profiles.filter(function (user) {
                return [user.display_name, user.username, roleLabels[user.role]]
                    .some((value) => value.toLocaleLowerCase().includes(query));
            });
        };

        vm.load = function () {
            vm.loading = true;
            vm.error = '';
            UserService.list().then(function (users) {
                profiles = users;
                vm.filter();
            }).catch(function (response) {
                vm.error = Api.errorMessage(response, 'Could not load user accounts.');
            }).finally(function () {
                vm.loading = false;
            });
        };

        vm.load();
    }]);

    app.controller('UserFormController', [
        '$location', '$routeParams', 'currentUser', 'UserService', 'Api', 'Notice', 'roleLabels',
        function ($location, $routeParams, currentUser, UserService, Api, Notice, roleLabels) {
            const vm = this;
            const userId = $routeParams.id;
            vm.isEditing = Boolean(userId);
            vm.editingSelf = String(currentUser.id) === userId;
            vm.roles = ['member', 'librarian', 'admin'].map((role) => ({ id: role, name: roleLabels[role] }));
            vm.profile = { username: '', display_name: '', role: 'member', is_active: true, password: '' };

            vm.load = function () {
                vm.loading = true;
                vm.loadError = '';
                UserService.list().then(function (users) {
                    const user = users.find((profile) => String(profile.id) === userId);
                    if (!user) {
                        vm.loadError = 'This account could not be found.';
                        return;
                    }
                    vm.profile = {
                        username: user.username,
                        display_name: user.display_name,
                        role: user.role,
                        is_active: user.is_active,
                        password: ''
                    };
                }).catch(function (response) {
                    vm.loadError = Api.errorMessage(response, 'Could not load this account.');
                }).finally(function () {
                    vm.loading = false;
                });
            };

            vm.save = function (form) {
                if (form.$invalid || vm.saving) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                const { password, ...profile } = vm.profile;
                if (password) {
                    profile.password = password;
                }
                const operation = vm.isEditing ? UserService.update(userId, profile) : UserService.create(profile);
                operation.then(function () {
                    Notice.set('users', vm.isEditing ? 'User account updated.' : 'User account created.');
                    $location.path('/users');
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not save this account.');
                }).finally(function () {
                    vm.saving = false;
                });
            };

            if (vm.isEditing) {
                vm.load();
            }
        }
    ]);
}());
