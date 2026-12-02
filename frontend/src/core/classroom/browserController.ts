export function browserController() {
  let id = sessionStorage.getItem('classroom-controller');
  if (!id) {
    id = crypto.randomUUID();
    sessionStorage.setItem('classroom-controller', id);
  }
  return id;
}
